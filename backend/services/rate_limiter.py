"""Global capacity, token-budget, daily-guard, and per-session rate limiter.

Protects free-tier Groq (8k TPM / 1k RPD) and Sarvam credits without adding
paid services:
- Admission control caps concurrent calls at MAX_ACTIVE_CALLS.
- Sliding 60s token-budget limiter (85% headroom) + LLM concurrency semaphore.
- Runtime sync from Groq x-ratelimit-* response headers.
- Persistent daily request counter (Redis -> MongoDB -> in-memory fallback).
- Per-session cooldown, turns/min cap, and max call duration guard.
"""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import logging
import time
from typing import Any, AsyncIterator, Optional

from limits_config import (
    GROQ_BUDGET_WAIT_TIMEOUT_S,
    GROQ_DAILY_REQUEST_GUARD,
    GROQ_DAILY_RESET_HOUR_UTC,
    GROQ_LLM_CONCURRENCY,
    GROQ_RPD_LIMIT,
    GROQ_TPM_HEADROOM_RATIO,
    GROQ_TPM_LIMIT,
    MAX_ACTIVE_CALLS,
    SESSION_MAX_DURATION_S,
    SESSION_MAX_TURNS_PER_MIN,
    SESSION_MIN_TURN_INTERVAL_S,
)

logger = logging.getLogger(__name__)


class RateLimitBusyError(RuntimeError):
    """Raised when global token budget or daily cap prevents an LLM call."""

    def __init__(self, reason: str = "busy"):
        super().__init__(reason)
        self.reason = reason  # "busy" | "daily_limit"


class _GlobalCapacityState:
    def __init__(self) -> None:
        self._active_calls: int = 0
        self._calls_lock = asyncio.Lock()

        # Sliding 60-second window of (monotonic_ts, tokens)
        self._token_events: deque[tuple[float, int]] = deque()
        self._budget_lock = asyncio.Lock()
        self._llm_sem: Optional[asyncio.Semaphore] = None
        self._sem_loop_id: int = 0

        # Runtime-updated limits from Groq headers
        self.observed_tpm_limit: int = GROQ_TPM_LIMIT
        self.observed_rpd_limit: int = GROQ_RPD_LIMIT
        self.header_remaining_tokens: Optional[int] = None
        self.header_remaining_requests: Optional[int] = None
        self.header_reset_tokens_s: Optional[float] = None
        self.header_updated_at: float = 0.0

        # In-memory fallback for daily request count keyed by bucket date string
        self._daily_date: str = ""
        self._daily_count: int = 0

    def get_semaphore(self) -> asyncio.Semaphore:
        try:
            lid = id(asyncio.get_running_loop())
        except RuntimeError:
            lid = 0
        if self._llm_sem is None or self._sem_loop_id != lid:
            self._llm_sem = asyncio.Semaphore(max(1, GROQ_LLM_CONCURRENCY))
            self._sem_loop_id = lid
        return self._llm_sem

    def _prune_tokens(self, now: float) -> int:
        cutoff = now - 60.0
        while self._token_events and self._token_events[0][0] < cutoff:
            self._token_events.popleft()
        return sum(tok for _, tok in self._token_events)

    def effective_tpm_budget(self) -> int:
        return max(1000, int(self.observed_tpm_limit * GROQ_TPM_HEADROOM_RATIO))

    @staticmethod
    def _parse_reset_seconds(raw: Optional[str]) -> Optional[float]:
        if not raw:
            return None
        s = raw.strip().lower()
        try:
            total = 0.0
            if "h" in s:
                h, s = s.split("h", 1)
                total += float(h) * 3600.0
            if "m" in s and "ms" not in s:
                m, s = s.split("m", 1)
                total += float(m) * 60.0
            if s.endswith("ms"):
                total += float(s[:-2]) / 1000.0
            elif s.endswith("s"):
                total += float(s[:-1])
            else:
                total += float(s)
            return total
        except (TypeError, ValueError):
            return None

    def update_from_headers(self, headers: dict[str, str]) -> None:
        """Update runtime budget from Groq x-ratelimit-* response headers."""
        now = time.monotonic()
        if "x-ratelimit-limit-tokens" in headers:
            try:
                self.observed_tpm_limit = int(headers["x-ratelimit-limit-tokens"])
            except (TypeError, ValueError):
                pass
        if "x-ratelimit-limit-requests" in headers:
            try:
                self.observed_rpd_limit = int(headers["x-ratelimit-limit-requests"])
            except (TypeError, ValueError):
                pass
        if "x-ratelimit-remaining-tokens" in headers:
            try:
                self.header_remaining_tokens = int(headers["x-ratelimit-remaining-tokens"])
                self.header_updated_at = now
            except (TypeError, ValueError):
                pass
        if "x-ratelimit-remaining-requests" in headers:
            try:
                self.header_remaining_requests = int(headers["x-ratelimit-remaining-requests"])
                self.header_updated_at = now
            except (TypeError, ValueError):
                pass
        if "x-ratelimit-reset-tokens" in headers:
            self.header_reset_tokens_s = self._parse_reset_seconds(headers.get("x-ratelimit-reset-tokens"))

    def current_day_bucket(self) -> str:
        now_utc = datetime.now(timezone.utc)
        shifted = now_utc - timedelta(hours=GROQ_DAILY_RESET_HOUR_UTC)
        return shifted.date().isoformat()

    async def try_acquire_call_slot(self) -> bool:
        async with self._calls_lock:
            if self._active_calls >= MAX_ACTIVE_CALLS:
                return False
            self._active_calls += 1
            return True

    async def release_call_slot(self) -> None:
        async with self._calls_lock:
            if self._active_calls > 0:
                self._active_calls -= 1

    @property
    def active_calls(self) -> int:
        return self._active_calls

    async def get_daily_requests(self) -> int:
        bucket = self.current_day_bucket()
        if self._daily_date != bucket:
            self._daily_date = bucket
            self._daily_count = 0

        try:
            from database.redis import get_redis_client
            redis = await get_redis_client()
            val = await redis.get(f"groq_daily_req:{bucket}")
            if val is not None:
                self._daily_count = max(self._daily_count, int(val))
                return self._daily_count
        except Exception:
            pass

        try:
            from database.mongodb import get_db
            db = get_db()
            if db is not None:
                doc = await asyncio.to_thread(
                    db["rate_limit_counters"].find_one,
                    {"_id": f"groq_daily_req:{bucket}"},
                )
                if doc and "count" in doc:
                    self._daily_count = max(self._daily_count, int(doc["count"]))
        except Exception:
            pass

        return self._daily_count

    async def increment_daily_requests(self) -> int:
        bucket = self.current_day_bucket()
        if self._daily_date != bucket:
            self._daily_date = bucket
            self._daily_count = 0
        self._daily_count += 1
        key = f"groq_daily_req:{bucket}"

        try:
            from database.redis import get_redis_client
            redis = await get_redis_client()
            new_val = await redis.incr(key)
            await redis.expire(key, 26 * 3600)
            self._daily_count = max(self._daily_count, int(new_val))
        except Exception:
            pass

        try:
            from database.mongodb import get_db
            db = get_db()
            if db is not None:
                await asyncio.to_thread(
                    db["rate_limit_counters"].update_one,
                    {"_id": key},
                    {"$inc": {"count": 1}, "$set": {"updated_at": datetime.now(timezone.utc)}},
                    upsert=True,
                )
        except Exception:
            pass

        return self._daily_count

    async def check_daily_allowed(self) -> bool:
        count = await self.get_daily_requests()
        if count >= GROQ_DAILY_REQUEST_GUARD:
            return False
        if self.header_remaining_requests is not None and self.header_remaining_requests <= max(
            0, self.observed_rpd_limit - GROQ_DAILY_REQUEST_GUARD
        ):
            # Also respect server-reported remaining RPD if tighter.
            if self.header_remaining_requests <= 5:
                return False
        return True

    @asynccontextmanager
    async def acquire_llm_budget(
        self,
        estimated_tokens: int = 500,
        timeout_s: float = GROQ_BUDGET_WAIT_TIMEOUT_S,
    ) -> AsyncIterator[None]:
        """Acquire daily guard, concurrency semaphore, and sliding 60s token budget."""
        if not await self.check_daily_allowed():
            raise RateLimitBusyError("daily_limit")

        sem = self.get_semaphore()
        deadline = time.monotonic() + max(0.1, timeout_s)
        acquired_sem = False
        reserved = False

        try:
            rem = max(0.05, deadline - time.monotonic())
            await asyncio.wait_for(sem.acquire(), timeout=rem)
            acquired_sem = True

            while True:
                now = time.monotonic()
                async with self._budget_lock:
                    used = self._prune_tokens(now)
                    budget = self.effective_tpm_budget()
                    # Also honor fresh (<10s old) server header remaining tokens
                    header_ok = True
                    if (
                        self.header_remaining_tokens is not None
                        and (now - self.header_updated_at) < 10.0
                        and self.header_remaining_tokens < estimated_tokens
                    ):
                        header_ok = False

                    if header_ok and (used + estimated_tokens <= budget or used == 0):
                        self._token_events.append((now, estimated_tokens))
                        reserved = True
                        break

                if time.monotonic() >= deadline:
                    raise RateLimitBusyError("busy")
                await asyncio.sleep(0.1)

            await self.increment_daily_requests()
            yield
        except asyncio.TimeoutError as exc:
            raise RateLimitBusyError("busy") from exc
        finally:
            if acquired_sem:
                sem.release()
            # Note: reserved tokens stay in the 60s window; actual usage adjusts via record_actual_tokens.

    def record_actual_tokens(self, actual_tokens: int, estimated_tokens: int = 500) -> None:
        """Adjust the sliding window by the delta between actual and estimated tokens."""
        delta = actual_tokens - estimated_tokens
        if delta != 0:
            self._token_events.append((time.monotonic(), delta))

    def snapshot(self) -> dict[str, Any]:
        now = time.monotonic()
        used_60s = max(0, self._prune_tokens(now))
        return {
            "active_calls": self._active_calls,
            "max_active_calls": MAX_ACTIVE_CALLS,
            "tokens_used_60s": used_60s,
            "tpm_limit": self.observed_tpm_limit,
            "tpm_soft_budget": self.effective_tpm_budget(),
            "requests_today": self._daily_count,
            "daily_request_guard": GROQ_DAILY_REQUEST_GUARD,
            "requests_left_today": max(0, GROQ_DAILY_REQUEST_GUARD - self._daily_count),
            "header_remaining_tokens": self.header_remaining_tokens,
            "header_remaining_requests": self.header_remaining_requests,
        }


_GLOBAL_STATE = _GlobalCapacityState()


def get_capacity_state() -> _GlobalCapacityState:
    return _GLOBAL_STATE


class SessionRateGuard:
    """Per-session turn cooldown, turns/min cap, and max call duration guard."""

    def __init__(
        self,
        *,
        min_interval_s: float = SESSION_MIN_TURN_INTERVAL_S,
        max_turns_per_min: int = SESSION_MAX_TURNS_PER_MIN,
        max_duration_s: float = SESSION_MAX_DURATION_S,
    ) -> None:
        self.min_interval_s = min_interval_s
        self.max_turns_per_min = max_turns_per_min
        self.max_duration_s = max_duration_s
        self.started_at = time.monotonic()
        self.last_turn_at: Optional[float] = None
        self.turn_times: deque[float] = deque()

    def check_and_record(self) -> Optional[str]:
        """Return None if turn is allowed, or 'duration_exceeded' / 'too_fast'."""
        now = time.monotonic()
        if (now - self.started_at) >= self.max_duration_s:
            return "duration_exceeded"
        if self.last_turn_at is not None and (now - self.last_turn_at) < self.min_interval_s:
            return "too_fast"
        cutoff = now - 60.0
        while self.turn_times and self.turn_times[0] < cutoff:
            self.turn_times.popleft()
        if len(self.turn_times) >= self.max_turns_per_min:
            return "too_fast"
        self.last_turn_at = now
        self.turn_times.append(now)
        return None

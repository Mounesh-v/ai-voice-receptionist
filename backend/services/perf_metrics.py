"""Lightweight per-turn performance instrumentation.

Uses ``contextvars.ContextVar`` and ``time.perf_counter()`` so async turns
remain isolated without changing function signatures or behavior.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional, TypeVar

import httpx

from config import GROQ_RETRY_AFTER_SHORT_MAX_S, GROQ_VOICE_TIMEOUT_SECONDS
from services.rate_limiter import get_capacity_state

logger = logging.getLogger("perf_metrics")

T = TypeVar("T")

_current_metrics: contextvars.ContextVar[Optional["TurnMetrics"]] = contextvars.ContextVar(
    "current_turn_metrics",
    default=None,
)


@dataclass
class TurnMetrics:
    turn_id: str
    conversation_id: str
    turn_started: float = field(default_factory=time.perf_counter)

    stt_ms: Optional[float] = None
    intent_classification_ms: float = 0.0
    intent_llm_ms: float = 0.0
    intent_llm_used: bool = False
    checkpoint_load_ms: float = 0.0
    checkpoint_save_ms: float = 0.0
    checkpoint_save_complete_ms: float = 0.0
    redis_ms: float = 0.0
    mongo_ms: float = 0.0

    embedding_ms: float = 0.0
    embedding_cache_hit: bool = False
    qdrant_search_ms: float = 0.0
    rag_cache_hit: bool = False
    rag_embedding_ms: float = 0.0
    rag_qdrant_search_ms: float = 0.0
    memory_embedding_ms: float = 0.0
    memory_qdrant_search_ms: float = 0.0
    memory_search_ms: float = 0.0
    memory_search_timed_out: bool = False
    shared_embed_task: Any = field(default=None, repr=False)

    llm_first_token_ms: Optional[float] = None
    llm_first_content_token_ms: Optional[float] = None
    llm_generation_ms: float = 0.0
    llm_calls_count: int = 0
    llm_calls: list[dict[str, Any]] = field(default_factory=list)
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    total_reasoning_tokens: int = 0

    groq_http_attempts: int = 0
    groq_retries: int = 0
    groq_429s: int = 0
    groq_ratelimit: dict[str, str] = field(default_factory=dict)

    tts_first_audio_ms: Optional[float] = None
    ttfa_ms: Optional[float] = None
    end_of_speech_to_first_audio_ms: Optional[float] = None
    text_done_ms: Optional[float] = None
    last_audio_ms: Optional[float] = None
    tool_exec_ms: float = 0.0
    whole_graph_ms: float = 0.0
    graph_transition_ms: float = 0.0
    tool_to_tts_handoff_ms: float = 0.0
    total_ms: float = 0.0

    route: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "turn_id": self.turn_id,
            "conversation_id": self.conversation_id,
            "route": self.route,
            "stt_ms": _r(self.stt_ms),
            "intent_classification_ms": round(self.intent_classification_ms, 2),
            "intent_llm_ms": round(self.intent_llm_ms, 2),
            "intent_llm_used": self.intent_llm_used,
            "checkpoint_load_ms": round(self.checkpoint_load_ms, 2),
            "checkpoint_save_ms": round(self.checkpoint_save_ms, 2),
            "checkpoint_save_complete_ms": round(self.checkpoint_save_complete_ms, 2),
            "redis_ms": round(self.redis_ms, 2),
            "mongo_ms": round(self.mongo_ms, 2),
            "embedding_ms": round(self.embedding_ms, 2),
            "embedding_cache_hit": self.embedding_cache_hit,
            "qdrant_search_ms": round(self.qdrant_search_ms, 2),
            "rag_cache_hit": self.rag_cache_hit,
            "rag_embedding_ms": round(self.rag_embedding_ms, 2),
            "rag_qdrant_search_ms": round(self.rag_qdrant_search_ms, 2),
            "memory_embedding_ms": round(self.memory_embedding_ms, 2),
            "memory_qdrant_search_ms": round(self.memory_qdrant_search_ms, 2),
            "memory_search_ms": round(self.memory_search_ms, 2),
            "memory_search_timed_out": self.memory_search_timed_out,
            "llm_first_token_ms": _r(self.llm_first_token_ms),
            "llm_first_content_token_ms": _r(self.llm_first_content_token_ms),
            "llm_generation_ms": round(self.llm_generation_ms, 2),
            "llm_calls_count": self.llm_calls_count,
            "llm_calls": self.llm_calls,
            "total_prompt_tokens": self.total_prompt_tokens,
            "total_completion_tokens": self.total_completion_tokens,
            "total_reasoning_tokens": self.total_reasoning_tokens,
            "groq_retries": self.groq_retries,
            "groq_429s": self.groq_429s,
            "groq_ratelimit": self.groq_ratelimit,
            "tts_first_audio_ms": _r(self.tts_first_audio_ms),
            "ttfa_ms": _r(self.ttfa_ms),
            "end_of_speech_to_first_audio_ms": _r(self.end_of_speech_to_first_audio_ms),
            "text_done_ms": _r(self.text_done_ms),
            "last_audio_ms": _r(self.last_audio_ms),
            "tool_exec_ms": round(self.tool_exec_ms, 2),
            "whole_graph_ms": round(self.whole_graph_ms, 2),
            "graph_transition_ms": round(self.graph_transition_ms, 2),
            "tool_to_tts_handoff_ms": round(self.tool_to_tts_handoff_ms, 2),
            "total_ms": round(self.total_ms, 2),
        }

    def log_json(self) -> str:
        line = json.dumps(self.to_dict(), ensure_ascii=False)
        print(f"[PERF] {line}", flush=True)
        return line


def _r(val: Optional[float]) -> Optional[float]:
    return None if val is None else round(val, 2)


def start_turn_metrics(
    conversation_id: str,
    turn_id: Optional[str] = None,
    stt_ms: Optional[float] = None,
) -> tuple[TurnMetrics, contextvars.Token]:
    metrics = TurnMetrics(
        turn_id=turn_id or uuid.uuid4().hex[:12],
        conversation_id=str(conversation_id),
        stt_ms=stt_ms,
    )
    token = _current_metrics.set(metrics)
    return metrics, token


def get_turn_metrics() -> Optional[TurnMetrics]:
    return _current_metrics.get()


def reset_turn_metrics(token: contextvars.Token) -> None:
    _current_metrics.reset(token)


def add_metric(field_name: str, ms: float) -> None:
    m = _current_metrics.get()
    if m is not None and hasattr(m, field_name):
        setattr(m, field_name, getattr(m, field_name) + ms)


def extract_usage_from_message(msg: Any) -> dict[str, int]:
    """Extract prompt/completion/reasoning token usage from a LangChain AIMessage or chunk."""
    if msg is None:
        return {}
    prompt = 0
    completion = 0
    reasoning = 0

    usage_meta = getattr(msg, "usage_metadata", None) or {}
    if isinstance(usage_meta, dict):
        prompt = int(usage_meta.get("input_tokens") or usage_meta.get("prompt_tokens") or 0)
        completion = int(usage_meta.get("output_tokens") or usage_meta.get("completion_tokens") or 0)
        details = usage_meta.get("output_token_details") or {}
        if isinstance(details, dict):
            reasoning = int(details.get("reasoning") or 0)

    resp_meta = getattr(msg, "response_metadata", None) or {}
    if isinstance(resp_meta, dict):
        tu = resp_meta.get("token_usage") or resp_meta.get("usage") or {}
        if isinstance(tu, dict):
            if not prompt:
                prompt = int(tu.get("prompt_tokens") or tu.get("input_tokens") or 0)
            if not completion:
                completion = int(tu.get("completion_tokens") or tu.get("output_tokens") or 0)
            cd = tu.get("completion_tokens_details") or {}
            if isinstance(cd, dict) and not reasoning:
                reasoning = int(cd.get("reasoning_tokens") or 0)

    out: dict[str, int] = {}
    if prompt:
        out["prompt_tokens"] = prompt
    if completion:
        out["completion_tokens"] = completion
    if reasoning:
        out["reasoning_tokens"] = reasoning
    return out


def extract_retry_after_seconds(exc: BaseException) -> Optional[float]:
    """Read retry-after header from a Groq / httpx 429 exception if available."""
    resp = getattr(exc, "response", None)
    if resp is not None:
        headers = getattr(resp, "headers", None) or {}
        ra = headers.get("retry-after") or headers.get("Retry-After")
        if ra is not None:
            try:
                return float(ra)
            except (TypeError, ValueError):
                pass
    m = _current_metrics.get()
    if m is not None and m.groq_ratelimit.get("retry-after"):
        try:
            return float(m.groq_ratelimit["retry-after"])
        except (TypeError, ValueError):
            pass
    return None


def is_rate_limit_error(exc: BaseException) -> bool:
    status = getattr(exc, "status_code", None)
    if status == 429:
        return True
    resp = getattr(exc, "response", None)
    if getattr(resp, "status_code", None) == 429:
        return True
    return "429" in str(exc) or "rate_limit" in str(exc).lower()


def is_connection_error(exc: BaseException) -> bool:
    """True for transient socket/loop/pool connection errors (not 429s or timeouts)."""
    if is_rate_limit_error(exc):
        return False
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, httpx.TimeoutException)):
        return False
    name = type(exc).__name__
    if name in ("APIConnectionError", "ConnectError", "RemoteProtocolError", "ReadError", "WriteError"):
        return True
    if isinstance(exc, (httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError)):
        return True
    msg = str(exc).lower()
    return "event loop is closed" in msg or "connection error" in msg or "server disconnected" in msg


_GROQ_CLIENTS_BY_LOOP: dict[int, httpx.AsyncClient] = {}


def get_groq_http_client(timeout_seconds: Optional[float] = None) -> httpx.AsyncClient:
    """Return a live httpx.AsyncClient bound to the current running event loop."""
    try:
        loop_id = id(asyncio.get_running_loop())
    except RuntimeError:
        loop_id = 0
    existing = _GROQ_CLIENTS_BY_LOOP.get(loop_id)
    if existing is not None and not existing.is_closed:
        return existing
    client = make_groq_async_client(timeout_seconds)
    _GROQ_CLIENTS_BY_LOOP[loop_id] = client
    return client


def reset_groq_http_client() -> None:
    """Drop the current loop's pooled Groq httpx.AsyncClient so the next call recreates it."""
    try:
        loop_id = id(asyncio.get_running_loop())
    except RuntimeError:
        loop_id = 0
    old = _GROQ_CLIENTS_BY_LOOP.pop(loop_id, None)
    if old is not None and not old.is_closed:
        try:
            asyncio.get_running_loop().create_task(old.aclose())
        except Exception:
            pass


def record_llm_call(
    duration_ms: float,
    *,
    role: str = "main",
    first_token_ms: Optional[float] = None,
    first_content_ms: Optional[float] = None,
    is_final_response: bool = False,
    usage: Optional[dict[str, int]] = None,
    error: Optional[str] = None,
    retry_after_s: Optional[float] = None,
) -> None:
    m = _current_metrics.get()
    if m is None:
        return

    entry: dict[str, Any] = {
        "role": role,
        "first_token_ms": _r(first_token_ms if first_token_ms is not None else duration_ms),
        "first_content_token_ms": _r(first_content_ms if first_content_ms is not None else duration_ms),
        "total_ms": round(duration_ms, 2),
    }
    if usage:
        entry["usage"] = dict(usage)
        m.total_prompt_tokens += int(usage.get("prompt_tokens", 0))
        m.total_completion_tokens += int(usage.get("completion_tokens", 0))
        m.total_reasoning_tokens += int(usage.get("reasoning_tokens", 0))
    if error:
        entry["error"] = error
    if retry_after_s is not None:
        entry["retry_after_s"] = round(retry_after_s, 2)
    m.llm_calls.append(entry)

    if role == "intent":
        m.intent_llm_ms += duration_ms
        return

    m.llm_calls_count += 1
    m.llm_generation_ms += duration_ms
    if is_final_response and not error:
        m.llm_first_token_ms = first_token_ms if first_token_ms is not None else duration_ms
        m.llm_first_content_token_ms = first_content_ms if first_content_ms is not None else duration_ms


async def invoke_groq_with_429_guard(
    coro_factory: Callable[[], Awaitable[T]],
    *,
    role: str = "main",
    is_final_response: bool = False,
    timeout_s: Optional[float] = None,
) -> T:
    """Call Groq once; on 429 with short retry-after retry once, else fail fast and log."""
    eff_timeout = timeout_s if timeout_s is not None else GROQ_VOICE_TIMEOUT_SECONDS
    for attempt in range(2):
        t0 = time.perf_counter()
        try:
            async with get_capacity_state().acquire_llm_budget(estimated_tokens=600):
                res = await asyncio.wait_for(coro_factory(), timeout=eff_timeout)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            usage = extract_usage_from_message(res)
            if usage:
                total_tok = int(usage.get("prompt_tokens", 0)) + int(usage.get("completion_tokens", 0))
                if total_tok > 0:
                    get_capacity_state().record_actual_tokens(total_tok, estimated_tokens=600)
            record_llm_call(
                elapsed_ms,
                role=role,
                is_final_response=is_final_response,
                usage=usage or None,
            )
            return res
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            ra = extract_retry_after_seconds(exc) if is_rate_limit_error(exc) else None
            record_llm_call(
                elapsed_ms,
                role=role,
                is_final_response=False,
                error=type(exc).__name__,
                retry_after_s=ra,
            )
            if (
                attempt == 0
                and is_connection_error(exc)
            ):
                logger.warning("Groq connection error on %s (%s); recreating client and retrying once", role, type(exc).__name__)
                reset_groq_http_client()
                m = _current_metrics.get()
                if m is not None:
                    m.groq_retries += 1
                continue
            if (
                attempt == 0
                and is_rate_limit_error(exc)
                and ra is not None
                and 0.0 <= ra <= GROQ_RETRY_AFTER_SHORT_MAX_S
            ):
                logger.warning("Groq 429 on %s with short retry-after=%.2fs; retrying once", role, ra)
                m = _current_metrics.get()
                if m is not None:
                    m.groq_retries += 1
                await asyncio.sleep(ra)
                continue
            raise


async def _on_groq_response(response: httpx.Response) -> None:
    m = _current_metrics.get()
    if m is None:
        return
    m.groq_http_attempts += 1
    if response.status_code == 429:
        m.groq_429s += 1
    if m.groq_http_attempts > (m.llm_calls_count + (1 if m.intent_llm_used else 0) + 1):
        m.groq_retries += 1

    rl: dict[str, str] = {}
    for k in (
        "x-ratelimit-limit-requests",
        "x-ratelimit-limit-tokens",
        "x-ratelimit-remaining-requests",
        "x-ratelimit-remaining-tokens",
        "x-ratelimit-reset-requests",
        "x-ratelimit-reset-tokens",
        "retry-after",
    ):
        v = response.headers.get(k)
        if v is not None:
            rl[k] = v
    if rl:
        m.groq_ratelimit = rl
        get_capacity_state().update_from_headers(rl)


def make_groq_async_client(timeout_seconds: Optional[float] = None) -> httpx.AsyncClient:
    """Create a shared async HTTP client for Groq that logs 429s, retries, and x-ratelimit headers."""
    t = timeout_seconds if timeout_seconds is not None else GROQ_VOICE_TIMEOUT_SECONDS
    return httpx.AsyncClient(
        event_hooks={"response": [_on_groq_response]},
        timeout=httpx.Timeout(t, connect=min(3.0, t)),
    )

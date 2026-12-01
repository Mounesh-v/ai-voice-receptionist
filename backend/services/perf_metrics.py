"""Lightweight per-turn performance instrumentation.

Uses ``contextvars.ContextVar`` and ``time.perf_counter()`` so async turns
remain isolated without changing function signatures or behavior.
"""

from __future__ import annotations

import contextvars
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx

logger = logging.getLogger("perf_metrics")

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
    redis_ms: float = 0.0
    mongo_ms: float = 0.0

    embedding_ms: float = 0.0
    qdrant_search_ms: float = 0.0
    rag_embedding_ms: float = 0.0
    rag_qdrant_search_ms: float = 0.0
    memory_embedding_ms: float = 0.0
    memory_qdrant_search_ms: float = 0.0
    memory_search_ms: float = 0.0
    memory_search_timed_out: bool = False

    llm_first_token_ms: Optional[float] = None
    llm_first_content_token_ms: Optional[float] = None
    llm_generation_ms: float = 0.0
    llm_calls_count: int = 0
    llm_calls: list[dict[str, Any]] = field(default_factory=list)

    groq_http_attempts: int = 0
    groq_retries: int = 0
    groq_429s: int = 0
    groq_ratelimit: dict[str, str] = field(default_factory=dict)

    tts_first_audio_ms: Optional[float] = None
    ttfa_ms: Optional[float] = None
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
            "redis_ms": round(self.redis_ms, 2),
            "mongo_ms": round(self.mongo_ms, 2),
            "embedding_ms": round(self.embedding_ms, 2),
            "qdrant_search_ms": round(self.qdrant_search_ms, 2),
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
            "groq_retries": self.groq_retries,
            "groq_429s": self.groq_429s,
            "groq_ratelimit": self.groq_ratelimit,
            "tts_first_audio_ms": _r(self.tts_first_audio_ms),
            "ttfa_ms": _r(self.ttfa_ms),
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


def record_llm_call(
    duration_ms: float,
    *,
    role: str = "main",
    first_token_ms: Optional[float] = None,
    first_content_ms: Optional[float] = None,
    is_final_response: bool = False,
) -> None:
    m = _current_metrics.get()
    if m is None:
        return

    entry = {
        "role": role,
        "first_token_ms": _r(first_token_ms if first_token_ms is not None else duration_ms),
        "first_content_token_ms": _r(first_content_ms if first_content_ms is not None else duration_ms),
        "total_ms": round(duration_ms, 2),
    }
    m.llm_calls.append(entry)

    if role == "intent":
        m.intent_llm_ms += duration_ms
        return

    m.llm_calls_count += 1
    m.llm_generation_ms += duration_ms
    if is_final_response:
        m.llm_first_token_ms = first_token_ms if first_token_ms is not None else duration_ms
        m.llm_first_content_token_ms = first_content_ms if first_content_ms is not None else duration_ms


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


def make_groq_async_client() -> httpx.AsyncClient:
    """Create a shared async HTTP client for Groq that logs 429s, retries, and x-ratelimit headers."""
    return httpx.AsyncClient(
        event_hooks={"response": [_on_groq_response]},
        timeout=httpx.Timeout(20.0, connect=5.0),
    )

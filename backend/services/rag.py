import asyncio
from collections import OrderedDict
import logging
import re
import time

from config import (
    QDRANT_SEARCH_TIMEOUT_MS,
    RAG_CACHE_TTL_SECONDS,
    RAG_EMBEDDING_TIMEOUT_MS,
    RAG_TOP_K,
)
from limits_config import FAQ_ANSWER_CACHE_MAXSIZE, FAQ_ANSWER_CACHE_TTL_S
from services.embeddings import embed_query_cached, invalidate_embedding_cache
from services.perf_metrics import add_metric, get_turn_metrics
from services.vector_store import async_search_chunks

logger = logging.getLogger(__name__)

# Normalized (business_id, query) -> (expires_at_monotonic, formatted_context)
_rag_cache: dict[tuple[str, str], tuple[float, str]] = {}

# Normalized (business_id, lang, query) -> (expires_at_monotonic, final_answer)
_faq_answer_cache: OrderedDict[tuple[str, str, str], tuple[float, str]] = OrderedDict()


def _normalize_query(q: str) -> str:
    return re.sub(r"\s+", " ", q.strip().lower().rstrip("?.!"))


def get_cached_faq_answer(
    question: str,
    business_id: str,
    language_code: str = "en-IN",
) -> str | None:
    """Return a cached final FAQ answer (0 LLM calls) if fresh."""
    if FAQ_ANSWER_CACHE_TTL_S <= 0:
        return None
    key = (business_id.strip(), language_code or "en-IN", _normalize_query(question))
    entry = _faq_answer_cache.get(key)
    if entry is None:
        return None
    expires_at, answer = entry
    if time.monotonic() < expires_at:
        _faq_answer_cache.move_to_end(key)
        return answer
    _faq_answer_cache.pop(key, None)
    return None


def set_cached_faq_answer(
    question: str,
    business_id: str,
    answer: str,
    language_code: str = "en-IN",
) -> None:
    if FAQ_ANSWER_CACHE_TTL_S <= 0 or not answer.strip():
        return
    key = (business_id.strip(), language_code or "en-IN", _normalize_query(question))
    _faq_answer_cache[key] = (time.monotonic() + FAQ_ANSWER_CACHE_TTL_S, answer)
    _faq_answer_cache.move_to_end(key)
    while len(_faq_answer_cache) > FAQ_ANSWER_CACHE_MAXSIZE:
        _faq_answer_cache.popitem(last=False)


def invalidate_rag_cache(business_id: str | None = None) -> None:
    """Clear cached RAG contexts, FAQ answers, and query embeddings (called on document re-ingestion)."""
    invalidate_embedding_cache()
    if business_id is None:
        _rag_cache.clear()
        _faq_answer_cache.clear()
        return
    bid = business_id.strip()
    for key in [k for k in _rag_cache if k[0] == bid]:
        _rag_cache.pop(key, None)
    for key in [k for k in _faq_answer_cache if k[0] == bid]:
        _faq_answer_cache.pop(key, None)


async def retrieve_business_context(
    question: str,
    business_id: str,
    limit: int = RAG_TOP_K,
    query_vector: list[float] | None = None,
) -> str:
    bid = business_id.strip()
    if not bid:
        raise ValueError("business_id is required.")

    cache_key = (bid, _normalize_query(question))
    if RAG_CACHE_TTL_SECONDS > 0:
        cached = _rag_cache.get(cache_key)
        if cached is not None:
            expires_at, context_text = cached
            if time.monotonic() < expires_at:
                m = get_turn_metrics()
                if m is not None:
                    m.rag_cache_hit = True
                return context_text
            _rag_cache.pop(cache_key, None)

    vec = query_vector
    if vec is None:
        m = get_turn_metrics()
        shared_task = getattr(m, "shared_embed_task", None) if m is not None else None
        t0 = time.perf_counter()
        try:
            if shared_task is not None:
                vec = await asyncio.wait_for(
                    asyncio.shield(shared_task),
                    timeout=RAG_EMBEDDING_TIMEOUT_MS / 1000.0,
                )
            else:
                vec = await asyncio.wait_for(
                    asyncio.to_thread(embed_query_cached, question),
                    timeout=RAG_EMBEDDING_TIMEOUT_MS / 1000.0,
                )
        except Exception as exc:
            logger.warning("RAG embedding timed out/failed: %r", exc)
            return ""
        finally:
            add_metric("rag_embedding_ms", (time.perf_counter() - t0) * 1000.0)

    if not vec:
        return ""

    t1 = time.perf_counter()
    try:
        results = await asyncio.wait_for(
            async_search_chunks(vec, bid, limit),
            timeout=QDRANT_SEARCH_TIMEOUT_MS / 1000.0,
        )
    except Exception as exc:
        logger.warning("RAG Qdrant search timed out/failed: %r", exc)
        return ""
    finally:
        qd_ms = (time.perf_counter() - t1) * 1000.0
        add_metric("rag_qdrant_search_ms", qd_ms)
        add_metric("qdrant_search_ms", qd_ms)

    if not results:
        return ""

    formatted = "\n\n".join(
        (
            f"[Source: {item['metadata'].get('filename', 'unknown')}, "
            f"page {item['metadata'].get('page', '?')}]\n"
            f"{item['text']}"
        )
        for item in results
    )
    if RAG_CACHE_TTL_SECONDS > 0:
        _rag_cache[cache_key] = (
            time.monotonic() + RAG_CACHE_TTL_SECONDS,
            formatted,
        )
    return formatted

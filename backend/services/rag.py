import asyncio
import logging
import re
import time

from config import (
    QDRANT_SEARCH_TIMEOUT_MS,
    RAG_CACHE_TTL_SECONDS,
    RAG_EMBEDDING_TIMEOUT_MS,
    RAG_TOP_K,
)
from services.embeddings import generate_embeddings
from services.perf_metrics import add_metric
from services.vector_store import search_chunks

logger = logging.getLogger(__name__)

# Normalized (business_id, query) -> (expires_at_monotonic, formatted_context)
_rag_cache: dict[tuple[str, str], tuple[float, str]] = {}


def _normalize_query(q: str) -> str:
    return re.sub(r"\s+", " ", q.strip().lower().rstrip("?.!"))


def invalidate_rag_cache(business_id: str | None = None) -> None:
    """Clear cached RAG contexts (called on document re-ingestion)."""
    if business_id is None:
        _rag_cache.clear()
        return
    bid = business_id.strip()
    for key in [k for k in _rag_cache if k[0] == bid]:
        _rag_cache.pop(key, None)


async def retrieve_business_context(
    question: str,
    business_id: str,
    limit: int = RAG_TOP_K,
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
                return context_text
            _rag_cache.pop(cache_key, None)

    # Run synchronous API and database calls off the event loop with hard timeouts.
    t0 = time.perf_counter()
    try:
        query_vectors = await asyncio.wait_for(
            asyncio.to_thread(generate_embeddings, [question]),
            timeout=RAG_EMBEDDING_TIMEOUT_MS / 1000.0,
        )
    except Exception as exc:
        logger.warning("RAG embedding timed out/failed: %r", exc)
        return ""
    finally:
        emb_ms = (time.perf_counter() - t0) * 1000.0
        add_metric("rag_embedding_ms", emb_ms)
        add_metric("embedding_ms", emb_ms)

    t1 = time.perf_counter()
    try:
        results = await asyncio.wait_for(
            asyncio.to_thread(search_chunks, query_vectors[0], bid, limit),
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

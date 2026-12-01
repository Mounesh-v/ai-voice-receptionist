import asyncio
import logging
import time

from config import QDRANT_SEARCH_TIMEOUT_MS, RAG_EMBEDDING_TIMEOUT_MS
from services.embeddings import generate_embeddings
from services.perf_metrics import add_metric
from services.vector_store import search_chunks

logger = logging.getLogger(__name__)


async def retrieve_business_context(
    question: str,
    business_id: str,
    limit: int = 5,
) -> str:
    if not business_id.strip():
        raise ValueError("business_id is required.")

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
        add_metric("embedding_ms", (time.perf_counter() - t0) * 1000.0)

    t1 = time.perf_counter()
    try:
        results = await asyncio.wait_for(
            asyncio.to_thread(search_chunks, query_vectors[0], business_id, limit),
            timeout=QDRANT_SEARCH_TIMEOUT_MS / 1000.0,
        )
    except Exception as exc:
        logger.warning("RAG Qdrant search timed out/failed: %r", exc)
        return ""
    finally:
        add_metric("qdrant_search_ms", (time.perf_counter() - t1) * 1000.0)

    if not results:
        return ""

    return "\n\n".join(
        (
            f"[Source: {item['metadata'].get('filename', 'unknown')}, "
            f"page {item['metadata'].get('page', '?')}]\n"
            f"{item['text']}"
        )
        for item in results
    )

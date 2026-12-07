"""Qdrant vector store client and startup collection initializer.

DEPLOYMENT NOTE: Qdrant must run next to the backend (e.g., localhost/sidecar
container via Docker on ports 6333 HTTP / 6334 gRPC) in production so vector
search stays <10ms instead of paying cross-region cloud RTT (~600-1800ms).
"""

import asyncio
import atexit
from pathlib import Path
from uuid import uuid4

from qdrant_client import AsyncQdrantClient, QdrantClient, models

from config import (
    QDRANT_ENABLED,
    QDRANT_URL,
    QDRANT_API_KEY,
    QDRANT_LOCAL_PATH,
    QDRANT_USE_LOCAL,
    QDRANT_COLLECTION_NAME,
    QDRANT_CLIENT_TIMEOUT_SECONDS,
    QDRANT_PREFER_GRPC,
)

EMBEDDING_DIMENSIONS = 768
COLLECTION_NAME = QDRANT_COLLECTION_NAME

client = None
async_client = None
_write_client = None
_collection_ready = False

if QDRANT_ENABLED:
    if QDRANT_USE_LOCAL:
        Path(QDRANT_LOCAL_PATH).mkdir(parents=True, exist_ok=True)
        try:
            client = QdrantClient(path=QDRANT_LOCAL_PATH)
            atexit.register(client.close)
            print(f"Qdrant embedded local vector store enabled at: {QDRANT_LOCAL_PATH}")
        except Exception as _lock_err:
            # Another local process (e.g. uvicorn reloader or concurrent test) holds the folder lock;
            # fall back cleanly to in-memory Qdrant so vector search never crashes.
            client = QdrantClient(":memory:")
            print(f"Qdrant local folder busy ({_lock_err}); using in-memory Qdrant vector store.")
        _write_client = client
        async_client = None
    else:
        _qdrant_kwargs = {
            "url": QDRANT_URL,
            "timeout": QDRANT_CLIENT_TIMEOUT_SECONDS,
            "prefer_grpc": QDRANT_PREFER_GRPC,
        }
        if QDRANT_API_KEY:
            _qdrant_kwargs["api_key"] = QDRANT_API_KEY
        client = QdrantClient(**_qdrant_kwargs)
        async_client = AsyncQdrantClient(**_qdrant_kwargs)

        _write_kwargs = {
            **_qdrant_kwargs,
            "timeout": max(float(QDRANT_CLIENT_TIMEOUT_SECONDS), 30.0),
        }
        _write_client = QdrantClient(**_write_kwargs)


def _require_qdrant() -> QdrantClient:
    if client is None:
        raise RuntimeError(
            "Qdrant is not configured. Set QDRANT_URL and QDRANT_API_KEY in the environment to enable vector search."
        )
    return client


def _get_write_client() -> QdrantClient | None:
    return _write_client or client


def initialize_payload_indexes() -> None:
    wclient = _get_write_client()
    if wclient is None or QDRANT_USE_LOCAL:
        return

    wclient.create_payload_index(
        collection_name=COLLECTION_NAME,
        field_name="business_id",
        field_schema=models.PayloadSchemaType.KEYWORD,
        wait=True,
    )
    wclient.create_payload_index(
        collection_name=COLLECTION_NAME,
        field_name="doc_id",
        field_schema=models.PayloadSchemaType.KEYWORD,
        wait=True,
    )


def initialize_collection() -> None:
    global _collection_ready
    wclient = _get_write_client()
    if wclient is None:
        return

    try:
        collections = wclient.get_collections().collections

        if any(c.name == COLLECTION_NAME for c in collections):
            info = wclient.get_collection(COLLECTION_NAME)
            vectors = info.config.params.vectors

            if isinstance(vectors, dict):
                vector_config = vectors.get("")
            else:
                vector_config = vectors

            if (
                vector_config is None
                or vector_config.size != EMBEDDING_DIMENSIONS
            ):
                raise RuntimeError(
                    f"Collection '{COLLECTION_NAME}' has an incompatible "
                    f"vector configuration: {vectors!r}. "
                    f"Expected {EMBEDDING_DIMENSIONS} dimensions."
                )

            if vector_config.distance != models.Distance.COSINE:
                raise RuntimeError(
                    f"Collection '{COLLECTION_NAME}' must use Cosine distance."
                )

            _collection_ready = True
            print(f"Qdrant collection '{COLLECTION_NAME}' is ready.")
            return

        wclient.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=models.VectorParams(
                size=EMBEDDING_DIMENSIONS,
                distance=models.Distance.COSINE,
            ),
        )
        _collection_ready = True
        print(f"Created Qdrant collection '{COLLECTION_NAME}'.")
    except Exception as exc:
        print(f"Qdrant is unavailable; continuing without vector storage: {exc}")


def init_vector_store() -> None:
    """Initialize Qdrant collection and payload indexes (called at app startup)."""
    try:
        initialize_collection()
        if _collection_ready:
            initialize_payload_indexes()
    except Exception as exc:
        print(f"Qdrant initialization failed; continuing without vector store: {exc}")


def store_chunks(
    chunks: list[dict],
    embeddings: list[list[float]],
    business_id: str,
) -> int:
    wclient = _get_write_client()
    if wclient is None:
        return 0

    if len(chunks) != len(embeddings):
        raise ValueError(
            "Each chunk must have exactly one embedding."
        )

    if not chunks:
        return 0

    if not _collection_ready:
        init_vector_store()

    points = []

    for chunk, embedding in zip(chunks, embeddings):
        if len(embedding) != EMBEDDING_DIMENSIONS:
            raise ValueError(
                f"Expected {EMBEDDING_DIMENSIONS}-dimensional embeddings."
            )

        payload = {
            "text": chunk["text"],
            "business_id": business_id,
            **chunk["metadata"],
        }

        points.append(
            models.PointStruct(
                id=str(uuid4()),
                vector=embedding,
                payload=payload,
            )
        )

    batch_size = 64
    for start in range(0, len(points), batch_size):
        wclient.upsert(
            collection_name=COLLECTION_NAME,
            points=points[start : start + batch_size],
            wait=True,
        )

    return len(points)


def search_chunks(
    query_embedding: list[float],
    business_id: str,
    limit: int = 5,
) -> list[dict]:
    if client is None:
        return []

    if len(query_embedding) != EMBEDDING_DIMENSIONS:
        raise ValueError(
            f"Expected {EMBEDDING_DIMENSIONS}-dimensional query embedding."
        )

    try:
        result = client.query_points(
            collection_name=COLLECTION_NAME,
            query=query_embedding,
            query_filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="business_id",
                        match=models.MatchValue(value=business_id),
                    )
                ]
            ),
            limit=limit,
            with_payload=["text", "filename", "page"],
        )
    except Exception:
        return []

    return [
        {
            "text": point.payload.get("text", ""),
            "metadata": {
                key: value
                for key, value in point.payload.items()
                if key not in {"text", "business_id"}
            },
            "score": point.score,
        }
        for point in result.points
    ]


async def async_search_chunks(
    query_embedding: list[float],
    business_id: str,
    limit: int = 5,
) -> list[dict]:
    if async_client is None:
        if client is None:
            return []
        return await asyncio.to_thread(search_chunks, query_embedding, business_id, limit)

    if len(query_embedding) != EMBEDDING_DIMENSIONS:
        raise ValueError(
            f"Expected {EMBEDDING_DIMENSIONS}-dimensional query embedding."
        )

    try:
        result = await async_client.query_points(
            collection_name=COLLECTION_NAME,
            query=query_embedding,
            query_filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="business_id",
                        match=models.MatchValue(value=business_id),
                    )
                ]
            ),
            limit=limit,
            with_payload=["text", "filename", "page"],
        )
    except Exception:
        return []

    return [
        {
            "text": (point.payload or {}).get("text", ""),
            "metadata": {
                key: value
                for key, value in (point.payload or {}).items()
                if key not in {"text", "business_id"}
            },
            "score": point.score,
        }
        for point in result.points
    ]


def delete_document_chunks(doc_id: str) -> bool:
    """Delete all Qdrant points associated with a knowledge document ID."""
    wclient = _get_write_client()
    if wclient is None or not doc_id:
        return False

    try:
        wclient.delete(
            collection_name=COLLECTION_NAME,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="doc_id",
                            match=models.MatchValue(value=doc_id),
                        )
                    ]
                )
            ),
            wait=True,
        )
        return True
    except Exception:
        return False


def get_collection_chunks(business_id: str, limit: int = 30) -> list[dict]:
    """Fetch stored document chunks for a business_id from Qdrant."""
    wclient = _get_write_client()
    if wclient is None or not business_id:
        return []

    try:
        points, _ = wclient.scroll(
            collection_name=COLLECTION_NAME,
            scroll_filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="business_id",
                        match=models.MatchValue(value=business_id),
                    )
                ]
            ),
            limit=limit,
            with_payload=["text", "doc_id", "filename", "category", "page", "chunk_index"],
            with_vectors=False,
        )
        return [
            {
                "text": (point.payload or {}).get("text", ""),
                "metadata": {
                    key: value
                    for key, value in (point.payload or {}).items()
                    if key not in {"text", "business_id"}
                },
            }
            for point in points
            if (point.payload or {}).get("text")
        ]
    except Exception:
        return []

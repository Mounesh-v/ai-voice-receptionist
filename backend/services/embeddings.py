from collections import OrderedDict
import re
import threading
import time
from google import genai
from google.genai import types

from config import (
    EMBEDDING_CACHE_MAXSIZE,
    EMBEDDING_CACHE_TTL_SECONDS,
    GEMINI_API_KEY,
)
from services.perf_metrics import add_metric, get_turn_metrics

MODEL_NAME = "gemini-embedding-2"
EMBEDDING_DIMENSIONS = 768

client = None

# Normalized query -> (expires_at_monotonic, vector)
_EMBED_CACHE: OrderedDict[str, tuple[float, list[float]]] = OrderedDict()
_EMBED_CACHE_LOCK = threading.Lock()

COMMON_HOSPITAL_FAQS = [
    "What are the hospital's visiting hours and emergency department timings?",
    "Where is the pharmacy located and what are the consultation fees?",
    "What are the OPD timings?",
    "Where is the hospital located?",
    "Is parking available at the hospital?",
    "नमस्ते, अस्पताल का समय क्या है?",
    "ನಮಸ್ಕಾರ, ಆಸ್ಪತ್ರೆಯ ಸಮಯ ಏನು?",
]


def _normalize_embed_query(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower().rstrip("?.!।"))


def invalidate_embedding_cache() -> None:
    """Clear the query-to-embedding TTL LRU cache (e.g. on document re-ingestion)."""
    with _EMBED_CACHE_LOCK:
        _EMBED_CACHE.clear()


def get_genai_client():
    global client
    if client is None:
        if not GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY is not configured in .env")
        client = genai.Client(
            api_key=GEMINI_API_KEY,
            # Long-lived client with HTTP/2 keep-alive connection reuse
            http_options=types.HttpOptions(timeout=10000),
        )
    return client


def embed_query_cached(query: str) -> list[float]:
    """Embed a single query with TTL LRU caching and TurnMetrics tracking."""
    key = _normalize_embed_query(query)
    now = time.monotonic()
    if key and EMBEDDING_CACHE_TTL_SECONDS > 0:
        with _EMBED_CACHE_LOCK:
            entry = _EMBED_CACHE.get(key)
            if entry is not None:
                expires_at, vec = entry
                if now < expires_at:
                    _EMBED_CACHE.move_to_end(key)
                    m = get_turn_metrics()
                    if m is not None:
                        m.embedding_cache_hit = True
                    return vec
                _EMBED_CACHE.pop(key, None)

    t0 = time.perf_counter()
    vec = generate_embeddings([query])[0]
    add_metric("embedding_ms", (time.perf_counter() - t0) * 1000.0)

    if key and EMBEDDING_CACHE_TTL_SECONDS > 0:
        with _EMBED_CACHE_LOCK:
            _EMBED_CACHE[key] = (time.monotonic() + EMBEDDING_CACHE_TTL_SECONDS, vec)
            _EMBED_CACHE.move_to_end(key)
            while len(_EMBED_CACHE) > EMBEDDING_CACHE_MAXSIZE:
                _EMBED_CACHE.popitem(last=False)
    return vec


def pre_warm_faq_embeddings() -> int:
    """Pre-embed common hospital FAQ questions into the TTL LRU cache at startup."""
    count = 0
    for q in COMMON_HOSPITAL_FAQS:
        try:
            embed_query_cached(q)
            count += 1
        except Exception:
            break
    return count


def generate_embeddings(
    texts: list[str],
    timeout_ms: int | None = None,
) -> list[list[float]]:
    if not texts:
        return []

    if timeout_ms is not None and timeout_ms > 10000:
        if not GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY is not configured in .env")
        genai_client = genai.Client(
            api_key=GEMINI_API_KEY,
            http_options=types.HttpOptions(timeout=timeout_ms),
        )
    else:
        genai_client = get_genai_client()
    vectors = []

    for text in texts:
        last_err = None
        result = None
        for attempt in range(2):
            try:
                result = genai_client.models.embed_content(
                    model=MODEL_NAME,
                    contents=types.Content(
                        parts=[
                            types.Part.from_text(text=text)
                        ]
                    ),
                    config=types.EmbedContentConfig(
                        output_dimensionality=EMBEDDING_DIMENSIONS,
                    ),
                )
                break
            except Exception as err:
                last_err = err
                if attempt == 0 and "timeout" in repr(err).lower():
                    continue
                raise
        if result is None and last_err is not None:
            raise last_err

        if not result.embeddings or len(result.embeddings) != 1:
            raise RuntimeError(
                "Gemini did not return exactly one embedding "
                "for the input text."
            )

        vector = result.embeddings[0].values

        if vector is None or len(vector) != EMBEDDING_DIMENSIONS:
            raise RuntimeError(
                "Gemini returned an unexpected embedding dimension."
            )

        vectors.append(vector)

    return vectors
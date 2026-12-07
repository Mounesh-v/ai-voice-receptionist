"""Semantic doctor/symptom matching & hospital-info indexing via Gemini + Qdrant.

Uses `gemini-embedding-2` (768-dim) and Qdrant cosine similarity search so
natural-language symptoms or informal terms (e.g. "bone doctor", "broken ankle",
"spine pain", "skin itching", "migraine", "child vaccination") map accurately
to the right specialist in MongoDB without hardcoding every synonym.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Optional
from uuid import NAMESPACE_URL, uuid5

from qdrant_client import models

from config import GEMINI_API_KEY, QDRANT_ENABLED, RAG_DEFAULT_BUSINESS_ID
from database.mongodb import get_db
from services.embeddings import (
    EMBEDDING_DIMENSIONS,
    embed_query_cached,
    generate_embeddings,
)
from services.vector_store import (
    COLLECTION_NAME as RAG_COLLECTION_NAME,
    client as qdrant_client,
    init_vector_store,
    store_chunks,
)

logger = logging.getLogger(__name__)

DOCTORS_COLLECTION_NAME = "doctors_semantic"

_sync_lock = threading.Lock()
_doctors_synced = False

# Clinical domain context enrichment so Gemini embeddings strongly align
# everyday patient phrasing (body parts, symptoms) with each specialty.
_SPECIALTY_CLINICAL_CONTEXT: dict[str, str] = {
    "orthopedics": (
        "Orthopedics bone doctor orthopedic surgeon: bones, fractures, broken bone, "
        "joint pain, knee pain, back pain, spine pain, shoulder pain, neck pain, "
        "ankle sprain, wrist injury, sports injury, arthritis, ligaments, skeleton, physiotherapy."
    ),
    "cardiology": (
        "Cardiology heart doctor cardiologist: heart, cardiac care, chest discomfort, "
        "blood pressure, hypertension, palpitations, irregular heartbeat, ECG, echocardiogram, "
        "cholesterol, cardiovascular checkup, shortness of breath on exertion."
    ),
    "dermatology": (
        "Dermatology skin doctor dermatologist: skin, rash, itching, allergy, hives, "
        "acne, pimples, eczema, psoriasis, fungal infection, hair fall, dandruff, "
        "scalp issues, nail infection, dark spots, pigmentation."
    ),
    "neurology": (
        "Neurology brain and nerve doctor neurologist: brain, nerves, headache, migraine, "
        "dizziness, vertigo, numbness, tingling, tremor, seizure, epilepsy, memory loss, "
        "stroke recovery, neuropathy, chronic head pain."
    ),
    "pediatrics": (
        "Pediatrics child and baby doctor pediatrician: children, kids, baby, infant, "
        "toddler, newborn, vaccination, immunization, child fever, child cough, pediatric "
        "growth checkup, school physical."
    ),
    "general physician": (
        "General Physician family doctor internal medicine: fever, cold, cough, flu, "
        "viral infection, sore throat, body ache, weakness, fatigue, stomach upset, "
        "acidity, diabetes check, routine physical, primary healthcare."
    ),
}


def _doctor_semantic_text(doc: dict[str, Any]) -> str:
    name = str(doc.get("name") or "").strip()
    spec = str(doc.get("specialization") or "").strip()
    dept = str(doc.get("department") or spec).strip()
    qual = str(doc.get("qualification") or "").strip()
    bio = str(doc.get("bio") or "").strip()

    extra = ""
    spec_low = spec.lower()
    for key, desc in _SPECIALTY_CLINICAL_CONTEXT.items():
        if key in spec_low or spec_low in key:
            extra = desc
            break

    return (
        f"Doctor: {name}. Department: {dept}. Specialization: {spec}. "
        f"Qualification: {qual}. {bio} {extra}"
    ).strip()


def _ensure_doctors_collection() -> bool:
    if not QDRANT_ENABLED or qdrant_client is None:
        return False
    try:
        cols = qdrant_client.get_collections().collections
        if not any(c.name == DOCTORS_COLLECTION_NAME for c in cols):
            qdrant_client.create_collection(
                collection_name=DOCTORS_COLLECTION_NAME,
                vectors_config=models.VectorParams(
                    size=EMBEDDING_DIMENSIONS,
                    distance=models.Distance.COSINE,
                ),
            )
            print(f"Created Qdrant collection '{DOCTORS_COLLECTION_NAME}'.")
        return True
    except Exception as exc:
        logger.warning("Failed to ensure doctors_semantic collection: %r", exc)
        return False


def sync_doctors_to_qdrant(force: bool = False) -> int:
    """Index all available MongoDB doctors into Qdrant using gemini-embedding-2."""
    global _doctors_synced
    if not QDRANT_ENABLED or qdrant_client is None or not GEMINI_API_KEY:
        return 0

    with _sync_lock:
        if not _ensure_doctors_collection():
            return 0

        db = get_db()
        if db is None:
            return 0

        docs = list(
            db["doctors"].find(
                {"available": True},
                {
                    "_id": 1,
                    "doctor_id": 1,
                    "name": 1,
                    "department": 1,
                    "specialization": 1,
                    "qualification": 1,
                    "bio": 1,
                },
            )
        )
        if not docs:
            return 0

        # Skip re-embedding if collection already has matching doctor count and not forced
        if not force:
            try:
                existing_count = qdrant_client.count(
                    collection_name=DOCTORS_COLLECTION_NAME,
                    exact=True,
                ).count
                if existing_count >= len(docs):
                    _doctors_synced = True
                    return existing_count
            except Exception:
                pass

        texts = [_doctor_semantic_text(d) for d in docs]
        try:
            vectors = generate_embeddings(texts, timeout_ms=15000)
        except Exception as exc:
            logger.warning("Doctor embedding generation failed: %r", exc)
            return 0

        points: list[models.PointStruct] = []
        for d, vec, text in zip(docs, vectors, texts):
            doc_id = str(d.get("doctor_id") or d["_id"])
            point_id = str(uuid5(NAMESPACE_URL, f"doctor:{doc_id}"))
            points.append(
                models.PointStruct(
                    id=point_id,
                    vector=vec,
                    payload={
                        "doctor_id": doc_id,
                        "name": str(d.get("name") or "").strip(),
                        "specialization": str(d.get("specialization") or "").strip(),
                        "department": str(d.get("department") or d.get("specialization") or "").strip(),
                        "text": text,
                    },
                )
            )

        qdrant_client.upsert(
            collection_name=DOCTORS_COLLECTION_NAME,
            points=points,
            wait=True,
        )
        _doctors_synced = True
        print(f"Indexed {len(points)} doctors into Qdrant '{DOCTORS_COLLECTION_NAME}' (gemini-embedding-2).")
        return len(points)


def semantic_match_doctor(
    query: str,
    *,
    min_score: float = 0.56,
    limit: int = 3,
) -> Optional[dict[str, Any]]:
    """Use Gemini embeddings + Qdrant cosine search to match symptoms/body parts to a doctor."""
    clean = (query or "").strip()
    if not clean or not QDRANT_ENABLED or qdrant_client is None or not GEMINI_API_KEY:
        return None

    try:
        if not _doctors_synced:
            sync_doctors_to_qdrant(force=False)
        if not _doctors_synced:
            return None

        vec = embed_query_cached(clean)
        result = qdrant_client.query_points(
            collection_name=DOCTORS_COLLECTION_NAME,
            query=vec,
            limit=max(1, limit),
            with_payload=["doctor_id", "name", "specialization", "department"],
        )
        if not result.points:
            return None

        top = result.points[0]
        score = float(top.score or 0.0)
        payload = top.payload or {}
        if score < min_score or not payload.get("doctor_id"):
            return None

        return {
            "id": str(payload["doctor_id"]),
            "name": str(payload.get("name") or ""),
            "specialization": str(payload.get("specialization") or ""),
            "department": str(payload.get("department") or ""),
            "score": round(score, 4),
        }
    except Exception as exc:
        logger.warning("semantic_match_doctor failed: %r", exc)
        return None


def sync_hospital_info_to_qdrant(business_id: str | None = None, force: bool = False) -> int:
    """Index structured MongoDB hospital_info sections into Qdrant RAG collection."""
    if not QDRANT_ENABLED or qdrant_client is None or not GEMINI_API_KEY:
        return 0

    bid = (business_id or "").strip() or RAG_DEFAULT_BUSINESS_ID or "demo-business-001"
    try:
        init_vector_store()
        if not force:
            existing = qdrant_client.count(
                collection_name=RAG_COLLECTION_NAME,
                count_filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="business_id",
                            match=models.MatchValue(value=bid),
                        )
                    ]
                ),
                exact=True,
            ).count
            if existing > 0:
                return existing

        from services.hospital_info import format_hospital_info_for_llm

        full_text = format_hospital_info_for_llm(bid)
        if not full_text.strip():
            return 0

        # Split into focused semantic chunks by section lines (3 lines per chunk)
        raw_lines = [ln.strip() for ln in full_text.splitlines() if ln.strip()]
        chunks: list[dict[str, Any]] = []
        step = 3
        for idx in range(0, len(raw_lines), step):
            chunk_text = "\n".join(raw_lines[idx : idx + step])
            chunks.append({
                "text": chunk_text,
                "metadata": {
                    "doc_id": f"HOSPITAL-INFO-{bid}",
                    "filename": "hospital_info_db",
                    "category": "Hospital Information",
                    "page": 1,
                    "chunk_index": idx // step,
                },
            })

        embeddings = generate_embeddings([c["text"] for c in chunks], timeout_ms=15000)
        stored = store_chunks(chunks=chunks, embeddings=embeddings, business_id=bid)
        print(f"Indexed {stored} hospital_info chunks into Qdrant '{RAG_COLLECTION_NAME}' (gemini-embedding-2).")
        return stored
    except Exception as exc:
        logger.warning("sync_hospital_info_to_qdrant failed: %r", exc)
        return 0

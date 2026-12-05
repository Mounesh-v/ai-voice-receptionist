"""Knowledge Gap Analytics: tracks unanswered hospital/policy questions in MongoDB.

Whenever the AI receptionist replies that it doesn't have information for a
caller's question (excluding intentional medical-advice safety refusals),
this service logs and aggregates the question in the `knowledge_gaps`
collection so admins can fill gaps in `hospital_info` or Knowledge Base PDFs.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hashlib
import logging
import re
from typing import Any, Optional

from database.mongodb import get_db

logger = logging.getLogger(__name__)

_BG_TASKS: set[asyncio.Task] = set()

_GAP_REPLY_RE = re.compile(
    r"\b("
    r"don'?t\s+have\s+(?:that|this|the|any|specific)?\s*(?:information|details?|data|info|records?)|"
    r"do\s+not\s+have\s+(?:that|this|the|any|specific)?\s*(?:information|details?|data|info|records?)|"
    r"no\s+(?:information|details?)\s+(?:available|on\s+that|about\s+that|right\s+now)|"
    r"not\s+sure\s+about\s+that|"
    r"unable\s+to\s+find\s+(?:that|the)\s+(?:information|details?)|"
    r"cannot\s+confirm\s+(?:that|those|this)|"
    r"i\s+couldn'?t\s+find\s+(?:that|any)\s+(?:information|details?)|"
    r"check\s+with\s+(?:the\s+|our\s+)?front\s+desk|"
    r"contact\s+(?:the\s+|our\s+)?front\s+desk\s+for\s+(?:that|more\s+details?)"
    r")\b|"
    r"(जानकारी\s+नहीं\s+है|मेरे\s+पास.*जानकारी\s+नहीं|ಮಾಹಿತಿ\s+ಇಲ್ಲ|ಮಾಹಿತಿ\s+ಲಭ್ಯವಿಲ್ಲ)",
    re.IGNORECASE,
)

# Intentional clinical-safety refusals are NOT knowledge gaps.
_MEDICAL_SAFETY_REFUSAL_RE = re.compile(
    r"\b("
    r"cannot\s+(?:prescribe|diagnose|recommend\s+medication|provide\s+medical\s+advice|give\s+medical\s+advice)|"
    r"can'?t\s+(?:prescribe|diagnose|recommend\s+medication|provide\s+medical\s+advice|give\s+medical\s+advice)|"
    r"not\s+(?:a\s+doctor|qualified\s+to\s+prescribe|able\s+to\s+give\s+medical\s+advice)|"
    r"medical\s+advice|prescribe\s+medication|antibiotic|dosage"
    r")\b",
    re.IGNORECASE,
)


def is_knowledge_gap_reply(answer: str) -> bool:
    """Return True if the assistant reply indicates missing hospital knowledge."""
    text = (answer or "").replace("\u2019", "'").replace("\u2018", "'").strip()
    if not text:
        return False
    if _MEDICAL_SAFETY_REFUSAL_RE.search(text):
        return False
    return bool(_GAP_REPLY_RE.search(text))


def _normalize_question(question: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\u0900-\u097f\u0c80-\u0cff\s]", " ", (question or "").lower())
    return " ".join(cleaned.split())[:180]


def record_knowledge_gap_sync(
    *,
    question: str,
    answer: str,
    language: str = "en-IN",
    user_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Persist or increment an unanswered question in MongoDB `knowledge_gaps`."""
    q_clean = (question or "").strip()
    if len(q_clean) < 6 or not is_knowledge_gap_reply(answer):
        return None

    norm_key = _normalize_question(q_clean)
    if not norm_key:
        return None

    db = get_db()
    if db is None:
        return None

    now_iso = datetime.now(timezone.utc).isoformat()
    gap_id = "GAP-" + hashlib.sha1(norm_key.encode("utf-8")).hexdigest()[:10].upper()

    try:
        col = db["knowledge_gaps"]
        col.update_one(
            {"gap_id": gap_id},
            {
                "$inc": {"count": 1},
                "$set": {
                    "latest_question": q_clean[:300],
                    "ai_reply_sample": (answer or "").strip()[:320],
                    "language": language or "en-IN",
                    "last_asked_at": now_iso,
                    "last_conversation_id": str(conversation_id or ""),
                    "status": "open",
                },
                "$setOnInsert": {
                    "gap_id": gap_id,
                    "normalized_key": norm_key,
                    "first_asked_at": now_iso,
                },
            },
            upsert=True,
        )
        return col.find_one({"gap_id": gap_id}, {"_id": 0})
    except Exception as exc:
        logger.warning("Failed to record knowledge gap: %r", exc)
        return None


def schedule_knowledge_gap_check(
    *,
    question: str,
    answer: str,
    language: str = "en-IN",
    user_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
) -> None:
    """Fire-and-forget knowledge gap check after a RAG response (0 ms live latency)."""
    if not is_knowledge_gap_reply(answer):
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        record_knowledge_gap_sync(
            question=question,
            answer=answer,
            language=language,
            user_id=user_id,
            conversation_id=conversation_id,
        )
        return

    task = loop.create_task(
        asyncio.to_thread(
            record_knowledge_gap_sync,
            question=question,
            answer=answer,
            language=language,
            user_id=user_id,
            conversation_id=conversation_id,
        )
    )
    _BG_TASKS.add(task)
    task.add_done_callback(_BG_TASKS.discard)


def list_knowledge_gaps(
    *,
    status_filter: Optional[str] = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Return knowledge gaps sorted by frequency + summary counters."""
    db = get_db()
    if db is None:
        return {"gaps": [], "summary": {"total_open": 0, "total_resolved": 0, "total_hits": 0}}

    col = db["knowledge_gaps"]
    query: dict[str, Any] = {}
    if status_filter in ("open", "resolved"):
        query["status"] = status_filter

    gaps = list(
        col.find(query, {"_id": 0})
        .sort([("status", 1), ("count", -1), ("last_asked_at", -1)])
        .limit(max(1, min(limit, 100)))
    )

    all_docs = list(col.find({}, {"_id": 0, "status": 1, "count": 1}))
    total_open = sum(1 for d in all_docs if d.get("status", "open") == "open")
    total_resolved = sum(1 for d in all_docs if d.get("status") == "resolved")
    total_hits = sum(int(d.get("count") or 0) for d in all_docs)

    return {
        "gaps": gaps,
        "summary": {
            "total_open": total_open,
            "total_resolved": total_resolved,
            "total_hits": total_hits,
        },
    }


def update_knowledge_gap_status(gap_id: str, new_status: str) -> Optional[dict[str, Any]]:
    """Mark a knowledge gap as 'resolved' or 'open'."""
    if new_status not in ("open", "resolved"):
        raise ValueError("status must be 'open' or 'resolved'")
    db = get_db()
    if db is None:
        raise RuntimeError("MongoDB connection unavailable")

    col = db["knowledge_gaps"]
    res = col.update_one(
        {"gap_id": gap_id},
        {
            "$set": {
                "status": new_status,
                "resolved_at": datetime.now(timezone.utc).isoformat() if new_status == "resolved" else None,
            }
        },
    )
    if res.matched_count == 0:
        return None
    return col.find_one({"gap_id": gap_id}, {"_id": 0})

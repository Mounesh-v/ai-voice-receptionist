"""Emergency escalation contacts store, 60s TTL cache, and zero-latency detector."""

from __future__ import annotations

from datetime import datetime, timezone
import re
import threading
import time
from typing import Any
from uuid import uuid4

from database.mongodb import get_conversations_collection, get_db

_SINGLETON_ID = "hospital_emergency_contacts"
_CACHE_TTL_SECONDS = 60.0

_cache_lock = threading.Lock()
_cached_contacts: list[dict[str, Any]] | None = None
_cache_expires_at: float = 0.0

DEFAULT_EMERGENCY_CONTACTS: list[dict[str, Any]] = [
    {
        "id": "ec-emergency-desk",
        "label": "24/7 Hospital Emergency Desk",
        "department": "Emergency & Trauma",
        "phone": "+91-80-4000-1111",
        "priority": 1,
        "is_active": True,
    },
    {
        "id": "ec-ambulance-dispatch",
        "label": "Ambulance Dispatch",
        "department": "24/7 Ambulance & ICU",
        "phone": "+91-80-4000-1080",
        "priority": 2,
        "is_active": True,
    },
    {
        "id": "ec-national-helpline",
        "label": "National Emergency Helpline (112)",
        "department": "National Emergency Response",
        "phone": "112",
        "priority": 3,
        "is_active": True,
    },
    {
        "id": "ec-front-desk",
        "label": "Hospital Front Desk",
        "department": "Reception & Triage",
        "phone": "+91-80-4000-1000",
        "priority": 4,
        "is_active": True,
    },
]

_CRITICAL_EMERGENCY_RE = re.compile(
    r"\b("
    r"chest\s+pain|heart\s+attack|cardiac\s+arrest|"
    r"can'?t\s+breathe|cannot\s+breathe|difficulty\s+breathing|trouble\s+breathing|shortness\s+of\s+breath|"
    r"severe\s+bleeding|heavy\s+bleeding|bleeding\s+heavily|"
    r"unconscious|passed\s+out|not\s+breathing|stopped\s+breathing|"
    r"won'?t\s+wake\s+up|not\s+waking\s+up|can'?t\s+wake\s+(?:him|her|them|up)|unresponsive|not\s+responding|"
    r"stroke|seizure|fitting|convulsion|"
    r"major\s+accident|road\s+accident|car\s+accident|bad\s+accident|"
    r"suicide|kill\s+myself|overdos(?:e|ed|ing)|poison(?:ed|ing)?|"
    r"(?:swallowed|took|ingested|drank)\s+(?:too\s+many|a\s+lot\s+of|all\s+the|multiple|several)?\s*(?:sleeping\s+)?(?:pills?|tablets?|capsules?|medicine|poison|bleach|chemical)|"
    r"choking|drowning|anaphylaxis|throat\s+closing|"
    r"medical\s+emergency|emergency\s+help|call\s+an?\s+ambulance|need\s+an?\s+ambulance"
    r")\b",
    re.IGNORECASE,
)

_MULTILINGUAL_EMERGENCY_TERMS = (
    # Hindi
    "सीने में दर्द",
    "दिल का दौरा",
    "हार्ट अटैक",
    "सांस नहीं",
    "साँस नहीं",
    "सांस लेने में तकलीफ",
    "बेहोश",
    "आपातकाल",
    "इमरजेंसी",
    "एम्बुलेंस",
    "एंबुलेंस",
    # Kannada
    "ಎದೆ ನೋವು",
    "ಹೃದಯಾಘಾತ",
    "ಉಸಿರಾಡಲು",
    "ಪ್ರಜ್ಞಾಹೀನ",
    "ತುರ್ತು",
    "ಆಂಬ್ಯುಲೆನ್ಸ್",
)

_HUMAN_HANDOFF_RE = re.compile(
    r"\b("
    r"talk\s+to\s+(?:a\s+)?(?:human|person|receptionist|someone|agent)|"
    r"speak\s+(?:to|with)\s+(?:a\s+)?(?:human|person|receptionist|someone|agent)|"
    r"connect\s+(?:me\s+)?(?:to|with)\s+(?:a\s+)?(?:human|receptionist|front\s+desk|person)|"
    r"real\s+person|human\s+agent|live\s+agent|transfer\s+me"
    r")\b",
    re.IGNORECASE,
)


def invalidate_emergency_contacts_cache() -> None:
    """Clear the in-memory 60-second TTL cache immediately on admin update."""
    global _cached_contacts, _cache_expires_at
    with _cache_lock:
        _cached_contacts = None
        _cache_expires_at = 0.0


def _normalize_contacts(raw_contacts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_contacts[:4], start=1):
        label = str(item.get("label") or "").strip()
        department = str(item.get("department") or "").strip()
        phone = str(item.get("phone") or "").strip()
        if not label or not phone:
            continue
        try:
            priority = int(item.get("priority", idx))
        except (TypeError, ValueError):
            priority = idx
        priority = max(1, min(4, priority))
        normalized.append({
            "id": str(item.get("id") or uuid4()),
            "label": label,
            "department": department or "Emergency Care",
            "phone": phone,
            "priority": priority,
            "is_active": bool(item.get("is_active", True)),
        })
    normalized.sort(key=lambda c: c["priority"])
    return normalized


def get_emergency_contacts(include_inactive: bool = False) -> list[dict[str, Any]]:
    """Return configured emergency contacts (60s TTL cache, auto-seeded on first read)."""
    global _cached_contacts, _cache_expires_at
    now = time.monotonic()
    with _cache_lock:
        if _cached_contacts is not None and now < _cache_expires_at:
            source = _cached_contacts
            return [dict(c) for c in source if include_inactive or c.get("is_active", True)]

    db = get_db()
    contacts: list[dict[str, Any]] = []
    if db is not None:
        col = db["hospital_settings"]
        doc = col.find_one({"_id": _SINGLETON_ID})
        if doc and isinstance(doc.get("contacts"), list) and doc["contacts"]:
            contacts = _normalize_contacts(doc["contacts"])
        else:
            contacts = [dict(c) for c in DEFAULT_EMERGENCY_CONTACTS]
            col.update_one(
                {"_id": _SINGLETON_ID},
                {
                    "$setOnInsert": {
                        "contacts": contacts,
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                        "updated_by": "system_seed",
                    }
                },
                upsert=True,
            )
    else:
        contacts = [dict(c) for c in DEFAULT_EMERGENCY_CONTACTS]

    with _cache_lock:
        _cached_contacts = [dict(c) for c in contacts]
        _cache_expires_at = time.monotonic() + _CACHE_TTL_SECONDS

    return [dict(c) for c in contacts if include_inactive or c.get("is_active", True)]


def upsert_emergency_contacts(
    contacts: list[dict[str, Any]],
    updated_by: str,
) -> list[dict[str, Any]]:
    """Validate, persist up to 4 contacts in MongoDB, and invalidate the TTL cache."""
    db = get_db()
    if db is None:
        raise RuntimeError("Database connection unavailable")

    normalized = _normalize_contacts(contacts)
    if not normalized:
        raise ValueError("At least one valid emergency contact is required.")

    now_iso = datetime.now(timezone.utc).isoformat()
    db["hospital_settings"].update_one(
        {"_id": _SINGLETON_ID},
        {
            "$set": {
                "contacts": normalized,
                "updated_at": now_iso,
                "updated_by": str(updated_by),
            }
        },
        upsert=True,
    )
    invalidate_emergency_contacts_cache()
    return normalized


def format_phone_for_tts(phone: str) -> str:
    """Format a phone number so Sarvam TTS pronounces every digit cleanly."""
    raw = (phone or "").strip()
    if not raw:
        return ""
    has_plus = raw.startswith("+")
    groups = [g for g in re.split(r"[^0-9]+", raw) if g]
    spoken_groups = [" ".join(list(group)) for group in groups]
    spoken = ", ".join(spoken_groups)
    return f"plus {spoken}" if has_plus and spoken else spoken


def detect_emergency_or_handoff(transcript: str) -> tuple[bool, str, str]:
    """Zero-latency (<2ms) check for clinical emergencies or human-handoff requests.

    Returns (matched, priority, reason) where priority is 'critical' or 'high'.
    """
    text = (transcript or "").strip()
    if not text:
        return (False, "", "")

    m_crit = _CRITICAL_EMERGENCY_RE.search(text)
    if m_crit:
        return (True, "critical", f"clinical_emergency:{m_crit.group(1).lower()}")

    for term in _MULTILINGUAL_EMERGENCY_TERMS:
        if term in text:
            return (True, "critical", f"clinical_emergency:{term}")

    if re.search(r"\bemergency\b", text, re.IGNORECASE) and not re.search(
        r"\b(hours|timing|timings|open|department\s+hours|operating\s+hours)\b",
        text,
        re.IGNORECASE,
    ):
        return (True, "critical", "clinical_emergency:emergency")

    m_handoff = _HUMAN_HANDOFF_RE.search(text)
    if m_handoff:
        return (True, "high", f"human_handoff:{m_handoff.group(1).lower()}")

    return (False, "", "")


def build_escalation_speech(
    priority: str,
    contacts: list[dict[str, Any]],
) -> tuple[str, str]:
    """Build (spoken_tts_text, ui_banner_message) from active emergency contacts."""
    primary = contacts[0] if contacts else DEFAULT_EMERGENCY_CONTACTS[0]
    secondary = contacts[1] if len(contacts) > 1 else None

    primary_spoken = format_phone_for_tts(primary["phone"])
    if priority == "critical":
        parts = [
            "This sounds like a medical emergency. Please stay calm.",
            f"Call our {primary['label']} immediately at {primary_spoken}.",
        ]
        if secondary:
            parts.append(
                f"You can also reach {secondary['label']} at {format_phone_for_tts(secondary['phone'])}."
            )
        if not any(c.get("phone", "").strip() == "112" for c in contacts[:2]):
            parts.append("If this is life-threatening, please call 1 1 2 or local emergency services right away.")
        ui_msg = f"Medical emergency detected. Contact our {primary['label']} immediately."
    else:
        parts = [
            f"I'm connecting you with our hospital team right away.",
            f"Please call our {primary['label']} at {primary_spoken}.",
        ]
        if secondary:
            parts.append(
                f"Or reach {secondary['label']} at {format_phone_for_tts(secondary['phone'])}."
            )
        ui_msg = f"Please contact our {primary['label']} for immediate human assistance."

    return (" ".join(parts), ui_msg)


def log_escalation(
    *,
    conversation_id: str,
    user_id: str,
    reason: str,
    priority: str,
    ai_summary: str,
) -> None:
    """Persist an escalation record and mark conversation outcome as 'Call transferred'."""
    db = get_db()
    if db is None:
        return

    now = datetime.now(timezone.utc)
    try:
        db["escalations"].insert_one({
            "conversation_id": str(conversation_id),
            "user_id": str(user_id),
            "reason": reason,
            "priority": priority,
            "ai_summary": ai_summary,
            "status": "escalated",
            "created_at": now.isoformat(),
        })
    except Exception:
        pass

    try:
        conversations = get_conversations_collection()
        if conversations is not None and conversation_id:
            conversations.update_one(
                {"_id": str(conversation_id)},
                {"$set": {"outcome": "Call transferred", "escalated_at": now}},
            )
    except Exception:
        pass

"""Pre-Visit Intake Summary generator and MongoDB persistence.

Extracts a structured clinical handoff brief (chief complaint, symptom tags,
patient notes, and 1-sentence doctor summary) from the caller's conversation
and attaches it directly to the booked appointment in MongoDB.

Designed to run fire-and-forget after booking so live voice/chat latency is
completely unaffected.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
import re
from typing import Any, Optional

from database.mongodb import get_db
from services.conversation_memory import get_conversation_history
from services.memory.stores import get_user_facts

logger = logging.getLogger(__name__)

_BG_TASKS: set[asyncio.Task] = set()

_SYMPTOM_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Fever", re.compile(r"\b(fever|high\s+temp\w*|bukhar|बुखार|ಜ್ವರ)\b", re.I)),
    ("Cough / Cold", re.compile(r"\b(cough|cold|flu|sneeze|runny\s+nose|khansi|खांसी|ಕೆಮ್ಮು|ಶೀತ)\b", re.I)),
    ("Skin Rash / Allergy", re.compile(r"\b(rash|itch\w*|allergy|allergic|eczema|acne|skin\s+problem|skin\s+doctor)\b", re.I)),
    ("Headache / Migraine", re.compile(r"\b(headache|migraine|head\s+pain|dizzy|dizziness|ತಲೆನೋವು|सिरदर्द)\b", re.I)),
    ("Chest / Heart", re.compile(r"\b(chest\s+pain|heart|palpitation\w*|blood\s+pressure|bp|hypertension)\b", re.I)),
    ("Joint / Bone Pain", re.compile(r"\b(knee\s+pain|back\s+pain|joint\s+pain|fracture|sprain|orthop\w*|bone\s+pain)\b", re.I)),
    ("Stomach / Digestive", re.compile(r"\b(stomach|abdom\w*|nausea|vomit\w*|diarrh\w*|acidity|gastric)\b", re.I)),
    ("Throat / ENT", re.compile(r"\b(sore\s+throat|throat\s+pain|ear\s+pain|sinus|tonsil)\b", re.I)),
    ("Pediatric / Child", re.compile(r"\b(child|baby|infant|kid|vaccination|immunization)\b", re.I)),
    ("General Checkup", re.compile(r"\b(checkup|check-up|routine|follow[\s-]?up|physical|consultation)\b", re.I)),
)

_CONFIRM_NOISE_RE = re.compile(
    r"^(yes|yeah|yep|ok|okay|sure|confirm|confirmed|please confirm|go ahead|"
    r"first|second|third|1|2|3|hi|hello|hey|thanks|thank you|haan|ji|houdu|sari)\b",
    re.I,
)


def build_intake_summary_sync(
    *,
    user_id: Optional[str],
    conversation_id: Optional[str],
    department: str = "",
    reason: str = "",
    initial_utterance: str = "",
    doctor_name: str = "",
) -> dict[str, Any]:
    """Deterministically build a structured pre-visit intake summary from conversation + facts."""
    user_utterances: list[str] = []
    if initial_utterance and initial_utterance.strip():
        user_utterances.append(initial_utterance.strip())

    if conversation_id and user_id:
        try:
            rows = get_conversation_history(str(conversation_id), str(user_id), limit=20)
            for row in rows or []:
                if row.get("role") == "user":
                    content = str(row.get("content") or "").strip()
                    if content and content not in user_utterances:
                        user_utterances.append(content)
        except Exception:
            pass

    meaningful = [
        u for u in user_utterances
        if len(u) >= 8 and not _CONFIRM_NOISE_RE.match(u.strip(".,!? "))
    ]
    combined_text = " ".join(meaningful + [reason or "", department or ""])

    symptoms: list[str] = []
    for label, pat in _SYMPTOM_PATTERNS:
        if pat.search(combined_text) and label not in symptoms:
            symptoms.append(label)

    # Pull durable caller facts (e.g. allergies, language preference)
    patient_notes: list[str] = []
    if user_id:
        try:
            patient_notes = [str(f).strip() for f in (get_user_facts(str(user_id)) or []) if str(f).strip()][:5]
        except Exception:
            patient_notes = []

    dept_clean = (department or "General consultation").strip()
    reason_clean = (reason or "").strip()

    if meaningful:
        # Prefer the utterance mentioning symptoms or booking reason
        primary = next(
            (u for u in meaningful if any(pat.search(u) for _, pat in _SYMPTOM_PATTERNS)),
            meaningful[0],
        )
        chief_complaint = primary[:220]
    elif reason_clean:
        chief_complaint = reason_clean[:220]
    else:
        chief_complaint = f"{dept_clean} consultation"

    symptom_part = f"Reported: {', '.join(symptoms)}." if symptoms else f"Department: {dept_clean}."
    doc_part = f" Booked with {doctor_name}." if doctor_name else ""
    notes_part = f" Notes: {'; '.join(patient_notes[:2])}." if patient_notes else ""
    summary_line = f"{symptom_part}{doc_part} Caller request: \"{chief_complaint[:140]}\".{notes_part}".strip()

    return {
        "chief_complaint": chief_complaint,
        "symptoms": symptoms,
        "department": dept_clean,
        "patient_notes": patient_notes,
        "summary_line": summary_line[:400],
        "conversation_id": str(conversation_id or ""),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def attach_intake_summary_to_appointment(
    *,
    appointment_id: str,
    user_id: Optional[str],
    conversation_id: Optional[str],
    department: str = "",
    reason: str = "",
    initial_utterance: str = "",
    doctor_name: str = "",
) -> Optional[dict[str, Any]]:
    """Generate and persist `intake_summary` onto the appointment document in MongoDB."""
    if not appointment_id:
        return None
    try:
        summary = build_intake_summary_sync(
            user_id=user_id,
            conversation_id=conversation_id,
            department=department,
            reason=reason,
            initial_utterance=initial_utterance,
            doctor_name=doctor_name,
        )
        db = get_db()
        if db is not None:
            db["appointments"].update_one(
                {"appointment_id": appointment_id},
                {"$set": {"intake_summary": summary}},
            )
        return summary
    except Exception as exc:
        logger.warning("Failed to attach intake summary to %s: %r", appointment_id, exc)
        return None


def schedule_intake_summary(
    *,
    appointment_id: str,
    user_id: Optional[str],
    conversation_id: Optional[str],
    department: str = "",
    reason: str = "",
    initial_utterance: str = "",
    doctor_name: str = "",
) -> None:
    """Fire-and-forget async task to attach Pre-Visit Intake Summary without adding latency."""
    if not appointment_id:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        attach_intake_summary_to_appointment(
            appointment_id=appointment_id,
            user_id=user_id,
            conversation_id=conversation_id,
            department=department,
            reason=reason,
            initial_utterance=initial_utterance,
            doctor_name=doctor_name,
        )
        return

    task = loop.create_task(
        asyncio.to_thread(
            attach_intake_summary_to_appointment,
            appointment_id=appointment_id,
            user_id=user_id,
            conversation_id=conversation_id,
            department=department,
            reason=reason,
            initial_utterance=initial_utterance,
            doctor_name=doctor_name,
        )
    )
    _BG_TASKS.add(task)
    task.add_done_callback(_BG_TASKS.discard)

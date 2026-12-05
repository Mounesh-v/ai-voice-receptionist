"""Sarvam STT keyterms cache, rapidfuzz post-STT normalization, and deterministic
spoken date/time parsing (Asia/Kolkata).
"""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
import re
from typing import Any, Optional
from zoneinfo import ZoneInfo

from rapidfuzz import fuzz

from database.mongodb import get_db

logger = logging.getLogger(__name__)

INDIA_TZ = ZoneInfo("Asia/Kolkata")

_CORE_KEYTERMS = [
    "appointment",
    "reschedule",
    "cancel",
    "Cardiology",
    "Dermatology",
    "Orthopedics",
    "Pediatrics",
    "Neurology",
    "General Physician",
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]

_WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}

_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}

_cached_keyterms: list[str] = list(_CORE_KEYTERMS[:50])
_cached_doctors: list[str] = []
_cached_departments: list[str] = [
    "Cardiology", "Dermatology", "Orthopedics",
    "Pediatrics", "Neurology", "General Physician", "General Medicine",
]


def refresh_hospital_keyterms() -> list[str]:
    """Load doctor names and departments from MongoDB and cache up to 50 Sarvam keyterms."""
    global _cached_keyterms, _cached_doctors, _cached_departments

    doctors: list[str] = []
    departments: set[str] = set(_cached_departments)

    try:
        db = get_db()
        if db is not None:
            for doc in db["doctors"].find({"available": True}, {"name": 1, "specialization": 1}):
                name = str(doc.get("name") or "").strip()
                spec = str(doc.get("specialization") or "").strip()
                if name:
                    doctors.append(name)
                if spec:
                    departments.add(spec)
    except Exception as exc:
        logger.warning("Failed to load doctor keyterms from MongoDB: %r", exc)

    if doctors:
        _cached_doctors = sorted(set(doctors))
    _cached_departments = sorted(departments)

    combined: list[str] = []
    seen: set[str] = set()
    for term in _cached_doctors + _cached_departments + _CORE_KEYTERMS:
        clean = term.strip()[:64]
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            combined.append(clean)
        if len(combined) >= 50:
            break

    _cached_keyterms = combined
    return list(_cached_keyterms)


def get_hospital_keyterms() -> list[str]:
    return list(_cached_keyterms)


def get_cached_doctors() -> list[str]:
    return list(_cached_doctors)


def normalize_transcript(
    text: str,
    *,
    doctor_names: Optional[list[str]] = None,
    departments: Optional[list[str]] = None,
    auto_threshold: float = 88.0,
    ambiguous_floor: float = 72.0,
    ambiguity_gap: float = 5.0,
) -> dict[str, Any]:
    """Fuzzy-normalize doctor names & departments conservatively.

    Returns:
      {
        "original": str,
        "text": str,
        "changed": bool,
        "ambiguous_doctors": list[str],
      }
    """
    original = (text or "").strip()
    if not original:
        return {"original": original, "text": original, "changed": False, "ambiguous_doctors": []}

    docs = doctor_names if doctor_names is not None else _cached_doctors
    depts = departments if departments is not None else _cached_departments

    normalized = original
    changed = False
    ambiguous_doctors: list[str] = []

    # Check "Dr. <token(s)>" or multi-word doctor name candidates
    if docs:
        dr_match = re.search(r"\b(?:dr\.?|doctor)\s+([a-zA-Z]+(?:\s+[a-zA-Z]+)?)", normalized, re.I)
        if dr_match:
            candidate = dr_match.group(0)
            scored = sorted(
                ((d, fuzz.WRatio(candidate.lower(), d.lower())) for d in docs),
                key=lambda x: x[1],
                reverse=True,
            )
            if len(scored) >= 2 and scored[0][1] >= ambiguous_floor and (scored[0][1] - scored[1][1]) <= ambiguity_gap:
                # Ambiguous match: do not auto-correct; ask caller to clarify.
                ambiguous_doctors = [scored[0][0], scored[1][0]]
            elif scored and scored[0][1] >= auto_threshold and candidate.lower() != scored[0][0].lower():
                normalized = normalized[: dr_match.start()] + scored[0][0] + normalized[dr_match.end() :]
                changed = True

    # Conservative single/two-word department fuzzy correction
    if depts:
        words = normalized.split()
        for i in range(len(words)):
            for span_len in (2, 1):
                if i + span_len > len(words):
                    continue
                span = " ".join(words[i : i + span_len]).strip(".,!?")
                if len(span) < 5:
                    continue
                scored = sorted(
                    ((dep, fuzz.ratio(span.lower(), dep.lower())) for dep in depts),
                    key=lambda x: x[1],
                    reverse=True,
                )
                if scored and scored[0][1] >= auto_threshold and span.lower() != scored[0][0].lower():
                    if len(scored) == 1 or (scored[0][1] - scored[1][1]) > ambiguity_gap:
                        normalized = re.sub(
                            rf"\b{re.escape(span)}\b",
                            scored[0][0],
                            normalized,
                            count=1,
                        )
                        changed = True
                        break

    if changed:
        logger.info("[STT-NORM] %r -> %r", original, normalized)

    return {
        "original": original,
        "text": normalized,
        "changed": changed,
        "ambiguous_doctors": ambiguous_doctors,
    }


def parse_spoken_datetime(
    text: str,
    *,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Deterministically parse spoken dates & times in Asia/Kolkata."""
    ref = (now or datetime.now(INDIA_TZ)).astimezone(INDIA_TZ)
    lower = (text or "").lower()

    parsed_date: Optional[str] = None
    parsed_time: Optional[str] = None

    # 1. Explicit YYYY-MM-DD
    iso_m = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", lower)
    if iso_m:
        parsed_date = iso_m.group(1)
    elif re.search(r"\b(today|tosay|tody|tday|aaj|आज)\b", lower) or "ಇಂದು" in lower:
        parsed_date = ref.date().isoformat()
    elif re.search(r"\b(day after tomorrow|parso|परसों)\b", lower) or "ನಾಡಿದ್ದು" in lower:
        parsed_date = (ref.date() + timedelta(days=2)).isoformat()
    elif re.search(r"\b(tomorrow|tomorow|tommorow|tmrw|tmr|kal|कल)\b", lower) or "ನಾಳೆ" in lower:
        parsed_date = (ref.date() + timedelta(days=1)).isoformat()
    else:
        for wd_name, wd_num in _WEEKDAYS.items():
            if re.search(rf"\b(?:next\s+)?{wd_name}\b", lower):
                days_ahead = (wd_num - ref.weekday()) % 7
                if days_ahead == 0 or f"next {wd_name}" in lower:
                    days_ahead = days_ahead or 7
                parsed_date = (ref.date() + timedelta(days=days_ahead)).isoformat()
                break

    # 2. Time parsing: "10:30 AM", "3 PM", "three PM", "kal subah"
    t_m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)\b", lower)
    if t_m:
        hh = int(t_m.group(1))
        mm = int(t_m.group(2) or 0)
        mer = t_m.group(3).replace(".", "")
        if mer == "pm" and hh < 12:
            hh += 12
        elif mer == "am" and hh == 12:
            hh = 0
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            parsed_time = f"{hh:02d}:{mm:02d}"
    else:
        baje_m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(?:baje|बजे|ಗಂಟೆಗೆ)\b", lower)
        w_m = re.search(
            r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s*(a\.?m\.?|p\.?m\.?)\b",
            lower,
        )
        if baje_m:
            hh = int(baje_m.group(1))
            mm = int(baje_m.group(2) or 0)
            if re.search(r"\b(afternoon|dopahar|evening|shaam|raat|night)\b", lower) and 1 <= hh < 12:
                hh += 12
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                parsed_time = f"{hh:02d}:{mm:02d}"
        elif w_m:
            hh = _NUMBER_WORDS[w_m.group(1)]
            mer = w_m.group(2).replace(".", "")
            if mer == "pm" and hh < 12:
                hh += 12
            elif mer == "am" and hh == 12:
                hh = 0
            parsed_time = f"{hh:02d}:00"
        elif re.search(r"\b(subah|morning)\b", lower):
            parsed_time = "09:00"
        elif re.search(r"\b(afternoon|dopahar)\b", lower):
            parsed_time = "14:00"
        elif re.search(r"\b(evening|shaam)\b", lower):
            parsed_time = "17:00"

    return {
        "date": parsed_date,
        "time": parsed_time,
        "ambiguous": False,
    }

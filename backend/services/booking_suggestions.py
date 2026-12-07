"""Deterministic suggestion-based booking & reschedule state machine.

Presents selectable doctor, date, time, and confirm options to the caller
(tap OR voice) with pre-selection, an "Other" path, deterministic ordinal/
name/date/time matching, and mid-booking info-question resume without adding
LLM calls or bloating LangGraph checkpoints.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
import json
import logging
import os
import re
import time
import uuid
from typing import Any, Optional
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from rapidfuzz import fuzz

from api.appointments import (
    AppointmentCreate,
    cancel_appointment_record,
    create_appointment_record,
    get_scheduled_appointments,
    reschedule_appointment_record,
)
from database.mongodb import get_db
from database.redis import get_redis_client
from services.appointment_tools import get_doctor_availability
from services.crud_tools import (
    clear_pending_action,
    get_pending_action,
    parse_local_datetime,
    save_pending_action,
)
from services.failsafe import classify_confirmation
from services.intake_summary import schedule_intake_summary
from services.perf_metrics import add_metric
from services.stt_normalization import parse_spoken_datetime

logger = logging.getLogger(__name__)

INDIA_TZ = ZoneInfo("Asia/Kolkata")
DOCTOR_CACHE_TTL_S = float(os.getenv("DOCTOR_CACHE_TTL_S", "60.0"))
BOOKING_SUGGESTION_TTL_S = int(os.getenv("BOOKING_SUGGESTION_TTL_S", "600"))
SUGGESTION_BUILD_TIMEOUT_S = float(os.getenv("SUGGESTION_BUILD_TIMEOUT_S", "4.0"))

_DOCTOR_CACHE: dict[str, Any] = {"expires_at": 0.0, "doctors": []}

# ---------------------------------------------------------------------------
# Localized templates (en-IN, hi-IN, kn-IN; other languages fall back to en-IN)
# ---------------------------------------------------------------------------
_TEMPLATES: dict[str, dict[str, str]] = {
    "doctor_prompt": {
        "en-IN": "I've selected {doctor}. You can pick another, or say 'other' to type or tell me a name.",
        "hi-IN": "मैंने {doctor} को चुना है। आप किसी और को चुन सकते हैं, या नाम बताने के लिए 'other' कहें।",
        "kn-IN": "ನಾನು {doctor} ಅವರನ್ನು ಆಯ್ಕೆ ಮಾಡಿದ್ದೇನೆ. ನೀವು ಬೇರೆಯವರನ್ನು ಆರಿಸಬಹುದು, ಅಥವಾ ಹೆಸರು ಹೇಳಲು 'other' ಎನ್ನಿ.",
    },
    "date_prompt": {
        "en-IN": "I've selected {date} for {doctor}. Pick another date or say 'other'.",
        "hi-IN": "{doctor} के लिए मैंने {date} चुनी है। दूसरी तारीख चुनें या 'other' कहें।",
        "kn-IN": "{doctor} ಅವರಿಗೆ {date} ದಿನಾಂಕವನ್ನು ಆರಿಸಲಾಗಿದೆ. ಬೇರೆ ದಿನಾಂಕ ಆರಿಸಿ ಅಥವಾ 'other' ಎನ್ನಿ.",
    },
    "time_prompt": {
        "en-IN": "I've selected {time} on {date} with {doctor}. Pick another slot or say 'other'.",
        "hi-IN": "{doctor} के साथ {date} को {time} चुना है। कोई और समय चुनें या 'other' कहें।",
        "kn-IN": "{doctor} ಅವರೊಂದಿಗೆ {date} ರಂದು {time} ಆಯ್ಕೆ ಮಾಡಲಾಗಿದೆ. ಬೇರೆ ಸಮಯ ಆರಿಸಿ ಅಥವಾ 'other' ಎನ್ನಿ.",
    },
    "confirm_prompt": {
        "en-IN": "Let me confirm: {doctor} on {date} at {time}. Is that correct?",
        "hi-IN": "पुष्टि कर लें: {doctor}, {date} को {time} बजे। क्या यह सही है?",
        "kn-IN": "ದೃಢೀಕರಿಸಿ: {doctor}, {date} ರಂದು {time} ಕ್ಕೆ. ಇದು ಸರಿಯೇ?",
    },
    "confirm_reschedule_prompt": {
        "en-IN": "Let me confirm: reschedule your appointment with {doctor} to {date} at {time}. Is that correct?",
        "hi-IN": "पुष्टि कर लें: {doctor} के साथ आपका अपॉइंटमेंट {date} को {time} बजे रीशेड्यूल करना है। क्या यह सही है?",
        "kn-IN": "ದೃಢೀಕರಿಸಿ: {doctor} ಅವರೊಂದಿಗಿನ ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಅನ್ನು {date} ರಂದು {time} ಕ್ಕೆ ಬದಲಾಯಿಸಬೇಕೇ?",
    },
    "confirm_cancel_prompt": {
        "en-IN": "Let me confirm: cancel your appointment with {doctor} on {date} at {time}. Are you sure?",
        "hi-IN": "पुष्टि कर लें: {doctor} के साथ {date} को {time} बजे का आपका अपॉइंटमेंट रद्द करना है। क्या आप सुनिश्चित हैं?",
        "kn-IN": "ದೃಢೀಕರಿಸಿ: {doctor} ಅವರೊಂದಿಗೆ {date} ರಂದು {time} ಕ್ಕೆ ಇರುವ ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ರದ್ದುಗೊಳಿಸಬೇಕೇ?",
    },
    "select_appt_reschedule": {
        "en-IN": "Which appointment would you like to reschedule? Tap one or say its number.",
        "hi-IN": "आप कौन सा अपॉइंटमेंट रीशेड्यूल करना चाहेंगे? कृपया एक चुनें।",
        "kn-IN": "ನೀವು ಯಾವ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಅನ್ನು ಬದಲಾಯಿಸಲು ಬಯಸುತ್ತೀರಿ? ಒಂದನ್ನು ಆರಿಸಿ.",
    },
    "select_appt_cancel": {
        "en-IN": "Which appointment would you like to cancel? Tap one or say its number.",
        "hi-IN": "आप कौन सा अपॉइंटमेंट रद्द करना चाहेंगे? कृपया एक चुनें।",
        "kn-IN": "ನೀವು ಯಾವ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಅನ್ನು ರದ್ದುಗೊಳಿಸಲು ಬಯಸುತ್ತೀರಿ? ಒಂದನ್ನು ಆರಿಸಿ.",
    },
    "appointment_cancelled_ok": {
        "en-IN": "Your appointment with {doctor} on {date} at {time} has been cancelled.",
        "hi-IN": "{doctor} के साथ {date} को {time} बजे का आपका अपॉइंटमेंट रद्द कर दिया गया है।",
        "kn-IN": "{doctor} ಅವರೊಂದಿಗೆ {date} ರಂದು {time} ಕ್ಕೆ ಇದ್ದ ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ರದ್ದುಗೊಳಿಸಲಾಗಿದೆ.",
    },
    "kept_appointment_ok": {
        "en-IN": "Okay, I've kept your appointment unchanged. How else can I help you?",
        "hi-IN": "ठीक है, आपका अपॉइंटमेंट वैसा ही रखा गया है। मैं और क्या मदद कर सकती हूँ?",
        "kn-IN": "ಸರಿ, ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಹಾಗೆಯೇ ಇರಿಸಲಾಗಿದೆ. ಬೇರೆ ಏನು ಸಹಾಯ ಮಾಡಲಿ?",
    },
    "no_appts_reschedule": {
        "en-IN": "You don't have any upcoming scheduled appointments to reschedule. Would you like to book a new appointment?",
        "hi-IN": "आपके पास रीशेड्यूल करने के लिए कोई आगामी अपॉइंटमेंट नहीं है। क्या आप नया अपॉइंटमेंट बुक करना चाहेंगे?",
        "kn-IN": "ಬದಲಾಯಿಸಲು ನಿಮಗೆ ಯಾವುದೇ ಮುಂಬರುವ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಇಲ್ಲ. ಹೊಸ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬುಕ್ ಮಾಡಲು ಬಯಸುವಿರಾ?",
    },
    "no_appts_cancel": {
        "en-IN": "You don't have any upcoming scheduled appointments to cancel. How else can I help you?",
        "hi-IN": "आपके पास रद्द करने के लिए कोई आगामी अपॉइंटमेंट नहीं है। मैं और क्या मदद कर सकती हूँ?",
        "kn-IN": "ರದ್ದುಗೊಳಿಸಲು ನಿಮಗೆ ಯಾವುದೇ ಮುಂಬರುವ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಇಲ್ಲ. ಬೇರೆ ಏನು ಸಹಾಯ ಮಾಡಲಿ?",
    },
    "other_doctor": {
        "en-IN": "Please say or type the doctor's name you prefer.",
        "hi-IN": "कृपया डॉक्टर का नाम बोलें या टाइप करें।",
        "kn-IN": "ದಯವಿಟ್ಟು ನಿಮಗೆ ಬೇಕಾದ ವೈದ್ಯರ ಹೆಸರನ್ನು ಹೇಳಿ ಅಥವಾ ಟೈಪ್ ಮಾಡಿ.",
    },
    "other_date": {
        "en-IN": "Please say or type your preferred date.",
        "hi-IN": "कृपया अपनी पसंदीदा तारीख बोलें या टाइप करें।",
        "kn-IN": "ದಯವಿಟ್ಟು ನಿಮಗೆ ಬೇಕಾದ ದಿನಾಂಕವನ್ನು ಹೇಳಿ ಅಥವಾ ಟೈಪ್ ಮಾಡಿ.",
    },
    "other_time": {
        "en-IN": "Please say or type your preferred time.",
        "hi-IN": "कृपया अपना पसंदीदा समय बोलें या टाइप करें।",
        "kn-IN": "ದಯವಿಟ್ಟು ನಿಮಗೆ ಬೇಕಾದ ಸಮಯವನ್ನು ಹೇಳಿ ಅಥವಾ ಟೈಪ್ ಮಾಡಿ.",
    },
    "ambiguous_doctor": {
        "en-IN": "Did you mean {d1} or {d2}? Please tap or say one.",
        "hi-IN": "क्या आपका मतलब {d1} या {d2} से था? कृपया एक चुनें।",
        "kn-IN": "ನೀವು {d1} ಅಥವಾ {d2} ಅವರನ್ನು ಕೇಳುತ್ತಿದ್ದೀರಾ? ದಯವಿಟ್ಟು ಒಂದನ್ನು ಆರಿಸಿ.",
    },
    "unresolved": {
        "en-IN": "I couldn't match that option. Please tap one of the choices or say 'other'.",
        "hi-IN": "मैं वह विकल्प समझ नहीं पाई। कृपया दिए गए विकल्पों में से चुनें या 'other' कहें।",
        "kn-IN": "ಆ ಆಯ್ಕೆಯನ್ನು ಗುರುತಿಸಲು ಸಾಧ್ಯವಾಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಆಯ್ಕೆಗಳಲ್ಲಿ ಒಂದನ್ನು ಆರಿಸಿ ಅಥವಾ 'other' ಎನ್ನಿ.",
    },
    "slot_taken": {
        "en-IN": "That slot was just booked. I've refreshed the available times with {next_time} selected.",
        "hi-IN": "वह समय अभी बुक हो गया। मैंने उपलब्ध समय अपडेट कर दिए हैं और {next_time} चुना है।",
        "kn-IN": "ಆ ಸಮಯ ಈಗಷ್ಟೇ ಬುಕ್ ಆಗಿದೆ. ಲಭ್ಯವಿರುವ ಸಮಯಗಳನ್ನು ನವೀಕರಿಸಲಾಗಿದೆ ಮತ್ತು {next_time} ಆಯ್ಕೆ ಮಾಡಲಾಗಿದೆ.",
    },
    "past_time": {
        "en-IN": "{time} on {date} has already passed and cannot be booked. Please pick an upcoming 30-minute slot below.",
        "hi-IN": "{date} को {time} का समय बीत चुका है, इसलिए यह बुक नहीं हो सकता। कृपया नीचे से आगामी 30-मिनट का स्लॉट चुनें।",
        "kn-IN": "{date} ರಂದು {time} ಸಮಯ ಈಗಾಗಲೇ ಕಳೆದಿದೆ, ಅದನ್ನು ಬುಕ್ ಮಾಡಲು ಸಾಧ್ಯವಿಲ್ಲ. ದಯವಿಟ್ಟು ಕೆಳಗಿನ ಮುಂಬರುವ 30 ನಿಮಿಷಗಳ ಸ್ಲಾಟ್ ಆರಿಸಿ.",
    },
    "invalid_slot_interval": {
        "en-IN": "Appointments are scheduled in 30-minute slots (on :00 or :30). Please pick one of the available slots below.",
        "hi-IN": "अपॉइंटमेंट 30-मिनट के स्लॉट (:00 या :30) में बुक होते हैं। कृपया नीचे उपलब्ध स्लॉट चुनें।",
        "kn-IN": "ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್‌ಗಳನ್ನು 30 ನಿಮಿಷಗಳ ಸ್ಲಾಟ್‌ಗಳಲ್ಲಿ (:00 ಅಥವಾ :30) ನಿಗದಿಪಡಿಸಲಾಗುತ್ತದೆ. ದಯವಿಟ್ಟು ಕೆಳಗಿನ ಲಭ್ಯವಿರುವ ಸ್ಲಾಟ್ ಆರಿಸಿ.",
    },
    "past_date": {
        "en-IN": "I can't book appointments for past dates, so here are the next available dates.",
        "hi-IN": "बीती तारीखों के लिए अपॉइंटमेंट बुक नहीं हो सकता, यहाँ अगली उपलब्ध तारीखें हैं।",
        "kn-IN": "ಕಳೆದ ದಿನಾಂಕಗಳಿಗೆ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬುಕ್ ಮಾಡಲು ಸಾಧ್ಯವಿಲ್ಲ, ಮುಂದಿನ ಲಭ್ಯವಿರುವ ದಿನಾಂಕಗಳು ಇಲ್ಲಿವೆ.",
    },
    "resume_line": {
        "en-IN": "Back to your booking: {summary}. Would you like to continue or change it?",
        "hi-IN": "आपकी बुकिंग पर वापस: {summary}। क्या आप इसे आगे बढ़ाना या बदलना चाहेंगे?",
        "kn-IN": "ನಿಮ್ಮ ಬುಕಿಂಗ್‌ಗೆ ಮರಳಿ: {summary}. ನೀವು ಮುಂದುವರಿಸಲು ಅಥವಾ ಬದಲಾಯಿಸಲು ಬಯಸುವಿರಾ?",
    },
    "booked_ok": {
        "en-IN": "Your appointment with {doctor} on {date} at {time} is confirmed.",
        "hi-IN": "{doctor} के साथ {date} को {time} बजे आपका अपॉइंटमेंट बुक हो गया है।",
        "kn-IN": "{doctor} ಅವರೊಂದಿಗೆ {date} ರಂದು {time} ಕ್ಕೆ ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ದೃಢಪಟ್ಟಿದೆ.",
    },
    "rescheduled_ok": {
        "en-IN": "Your appointment has been rescheduled to {date} at {time}.",
        "hi-IN": "आपका अपॉइंटमेंट {date} को {time} बजे के लिए रीशेड्यूल हो गया है।",
        "kn-IN": "ನಿಮ್ಮ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ {date} ರಂದು {time} ಕ್ಕೆ ಬದಲಾಯಿಸಲಾಗಿದೆ.",
    },
    "cancelled_ok": {
        "en-IN": "No problem, I've cancelled that booking request. How else can I help you?",
        "hi-IN": "ठीक है, मैंने यह बुकिंग रद्द कर दी है। मैं और क्या मदद कर सकती हूँ?",
        "kn-IN": "ಸರಿ, ನಾನು ಈ ಬುಕಿಂಗ್ ವಿನಂತಿಯನ್ನು ರದ್ದುಗೊಳಿಸಿದ್ದೇನೆ. ಬೇರೆ ಏನು ಸಹಾಯ ಮಾಡಲಿ?",
    },
}


def _tpl(key: str, lang: str, **kwargs: Any) -> str:
    lcode = lang if lang in ("en-IN", "hi-IN", "kn-IN") else "en-IN"
    raw = (_TEMPLATES.get(key) or {}).get(lcode) or (_TEMPLATES.get(key) or {}).get("en-IN", "")
    return raw.format(**kwargs)


# ---------------------------------------------------------------------------
# Compact Redis state (never stored in LLM messages/checkpoint)
# ---------------------------------------------------------------------------

def _state_key(conversation_id: str) -> str:
    safe = re.sub(r"[^a-zA-Z0-9_-]", "", conversation_id or "")
    return f"booking_sugg_state:{safe}"


async def get_booking_state(conversation_id: str) -> Optional[dict[str, Any]]:
    if not conversation_id:
        return None
    try:
        redis = await get_redis_client()
        raw = await redis.get(_state_key(conversation_id))
        if not raw:
            return None
        data = json.loads(raw)
        if time.time() - float(data.get("created_at") or 0) > BOOKING_SUGGESTION_TTL_S:
            await redis.delete(_state_key(conversation_id))
            return None
        return data
    except Exception as exc:
        logger.warning("get_booking_state failed: %r", exc)
        return None


async def save_booking_state(conversation_id: str, state: dict[str, Any]) -> None:
    if not conversation_id:
        return
    try:
        state["created_at"] = time.time()
        redis = await get_redis_client()
        await redis.set(_state_key(conversation_id), json.dumps(state), ex=BOOKING_SUGGESTION_TTL_S)
    except Exception as exc:
        logger.warning("save_booking_state failed: %r", exc)


async def clear_booking_state(conversation_id: str) -> None:
    if not conversation_id:
        return
    try:
        redis = await get_redis_client()
        await redis.delete(_state_key(conversation_id))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Cached Doctor Directory (projection + limit 5, 60s TTL)
# ---------------------------------------------------------------------------

def invalidate_doctor_cache() -> None:
    _DOCTOR_CACHE["expires_at"] = 0.0
    _DOCTOR_CACHE["doctors"] = []


def _fetch_doctors_sync() -> list[dict[str, Any]]:
    now_mono = time.monotonic()
    if _DOCTOR_CACHE["doctors"] and now_mono < _DOCTOR_CACHE["expires_at"]:
        return list(_DOCTOR_CACHE["doctors"])

    t0 = time.perf_counter()
    try:
        db = get_db()
        if db is None:
            return []
        rows = list(
            db["doctors"]
            .find(
                {"available": True},
                {"_id": 1, "doctor_id": 1, "name": 1, "specialization": 1, "qualification": 1, "experience": 1},
            )
            .limit(20)
        )
        out = [
            {
                "id": str(d.get("doctor_id") or d["_id"]),
                "name": str(d.get("name") or "").strip(),
                "specialization": str(d.get("specialization") or "").strip(),
                "qualification": str(d.get("qualification") or "").strip(),
                "experience": d.get("experience"),
            }
            for d in rows
            if d.get("name")
        ]
        _DOCTOR_CACHE["doctors"] = out
        _DOCTOR_CACHE["expires_at"] = time.monotonic() + DOCTOR_CACHE_TTL_S
        return list(out)
    finally:
        add_metric("mongo_ms", (time.perf_counter() - t0) * 1000.0)


# ---------------------------------------------------------------------------
# Deterministic Detectors: Mid-booking info questions, Ordinals, Other/Change
# ---------------------------------------------------------------------------

_INFO_QUESTION_RE = re.compile(
    r"\b(hours?|timings?|open|close|fees?|cost|price|parking|location|address|"
    r"insurance|cashless|pharmacy|medicine|qualification|experience|degree|specialty|"
    r"specialization|where is|how much|what are|do you accept|is there)\b|"
    r"(अस्पताल|समय|फ़ीस|फीस|पार्किंग|पता|इंश्योरेंस|फार्मेसी|योग्यता|अनुभव)|"
    r"(ಆಸ್ಪತ್ರೆ|ಸಮಯ|ಶುಲ್ಕ|ಪಾರ್ಕಿಂಗ್|ವಿಳಾಸ|ವಿಮೆ|ಫಾರ್ಮಸಿ|ಅರ್ಹತೆ|ಅನುಭವ)",
    re.I,
)
_DOCTOR_INFO_RE = re.compile(
    r"\b(qualification|degree|experience|years|specialty|specialization)\b|"
    r"(योग्यता|अनुभव|अर्हते|ಅನುಭವ)",
    re.I,
)
_OTHER_RE = re.compile(r"^\s*(other|different|someone else|another|कोई और|दूसरा|ಬೇರೆ)\s*$", re.I)
_CHANGE_RE = re.compile(r"\b(change|back|edit|modify|different|बदलो|बदलना|ಬದಲಾಯಿಸಿ)\b", re.I)

_ORDINALS: dict[str, int] = {
    "first": 0, "1st": 0, "one": 0, "1": 0, "first one": 0, "पहला": 0, "ಮೊದಲ": 0,
    "second": 1, "2nd": 1, "two": 1, "2": 1, "second one": 1, "दूसरा": 1, "ಎರಡನೇ": 1,
    "third": 2, "3rd": 2, "three": 2, "3": 2, "third one": 2, "तीसरा": 2, "ಮೂರನೇ": 2,
    "fourth": 3, "4th": 3, "four": 3, "4": 3, "fourth one": 3,
    "fifth": 4, "5th": 4, "five": 4, "5": 4, "fifth one": 4,
}

_SPEC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Cardiology": ("cardiologist", "cardiology", "heart", "chest", "heart doctor"),
    "Dermatology": ("dermatologist", "dermatology", "skin", "rash", "acne", "eczema", "skin doctor"),
    "Neurology": ("neurologist", "neurology", "brain", "headache", "migraine", "nerve", "brain doctor"),
    "Orthopedics": ("orthopedic", "orthopedics", "orthopaedic", "bone", "joint", "fracture", "knee", "bone doctor"),
    "Pediatrics": ("pediatrician", "pediatrics", "child", "baby", "kids", "child doctor", "kids doctor"),
    "General Physician": ("general physician", "physician", "fever", "cold", "general", "family doctor"),
}

_EXPLICIT_DR_NAME_RE = re.compile(r"\bdr\.?\s+([a-z][a-z\-']+(?:\s+[a-z][a-z\-']+)?)", re.I)
_DR_NAME_STOPWORDS = {
    "today", "tomorrow", "yesterday", "tonight", "now", "next", "this",
    "on", "at", "for", "in", "by", "from", "to", "with", "please", "plz",
    "morning", "afternoon", "evening", "night", "kal", "aaj", "parso",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
}
_PAST_DATE_WORD_RE = re.compile(r"\b(yesterday|last\s+week|last\s+month|last\s+night)\b", re.I)


def is_mid_booking_info_question(text: str) -> bool:
    """Deterministically detect an info question asked mid-booking."""
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    return bool(_INFO_QUESTION_RE.search(cleaned))


def _format_time_12h(hhmm: str) -> str:
    try:
        hh, mm = [int(x) for x in hhmm.split(":")]
        suffix = "AM" if hh < 12 else "PM"
        h12 = hh % 12 or 12
        return f"{h12}:{mm:02d} {suffix}"
    except Exception:
        return hhmm


def _format_slot_range_12h(hhmm: str, duration_min: int = 30) -> str:
    """Format a 30-min slot range like '12:00 – 12:30 PM' or '11:30 AM – 12:00 PM'."""
    try:
        hh, mm = [int(x) for x in hhmm.split(":")]
        start_dt = datetime(2000, 1, 1, hh, mm)
        end_dt = start_dt + timedelta(minutes=duration_min)
        s_suf = "AM" if start_dt.hour < 12 else "PM"
        e_suf = "AM" if end_dt.hour < 12 else "PM"
        sh = start_dt.hour % 12 or 12
        eh = end_dt.hour % 12 or 12
        if s_suf == e_suf:
            return f"{sh}:{start_dt.minute:02d} – {eh}:{end_dt.minute:02d} {e_suf}"
        return f"{sh}:{start_dt.minute:02d} {s_suf} – {eh}:{end_dt.minute:02d} {e_suf}"
    except Exception:
        return "30 min"


def _validate_slot_request(
    iso_date: str | None,
    hhmm: str | None,
    now_ist: datetime | None = None,
) -> tuple[bool, Optional[str]]:
    """Validate requested date/time against 30-min boundaries and current IST time.

    Returns ``(True, None)`` when valid, or ``(False, reason_key)`` where
    ``reason_key`` is one of ``"past_date"``, ``"past_time"``, ``"invalid_slot_interval"``.
    """
    now_dt = now_ist or datetime.now(INDIA_TZ)
    target_d: Optional[date] = None
    if iso_date:
        try:
            target_d = date.fromisoformat(iso_date)
        except ValueError:
            return (False, "past_date")
        if target_d < now_dt.date():
            return (False, "past_date")

    if hhmm:
        try:
            hh, mm = [int(x) for x in hhmm.split(":")]
        except Exception:
            return (False, "invalid_slot_interval")
        if mm not in (0, 30):
            return (False, "invalid_slot_interval")
        check_date = target_d or now_dt.date()
        slot_dt = datetime(check_date.year, check_date.month, check_date.day, hh, mm, tzinfo=INDIA_TZ)
        if slot_dt <= now_dt:
            return (False, "past_time")

    return (True, None)


def _format_date_spoken(iso_date: str) -> str:
    try:
        d = date.fromisoformat(iso_date)
        return d.strftime("%a, %b %d")
    except Exception:
        return iso_date


def _extract_hhmm_slots(avail: dict[str, Any]) -> list[str]:
    now_ist = datetime.now(INDIA_TZ)
    out: list[str] = []
    for s in avail.get("slots") or []:
        if not s.get("available"):
            continue
        try:
            dt = datetime.fromisoformat(s["start"]).astimezone(INDIA_TZ)
            # Never show past slots or off-boundary slots in the popup.
            if dt <= now_ist or dt.minute not in (0, 30):
                continue
            out.append(dt.strftime("%H:%M"))
        except Exception:
            continue
    return out


def _build_summary_meta(state: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    if state.get("doctor_name"):
        out["doctor"] = str(state["doctor_name"])
    if state.get("department"):
        out["department"] = str(state["department"])
    if state.get("date"):
        out["date"] = _format_date_spoken(str(state["date"]))
    if state.get("time"):
        out["time"] = _format_time_12h(str(state["time"]))
    return out


def _appt_ist_date_time(appt: dict[str, Any]) -> tuple[str, str]:
    raw = appt.get("appointment_start")
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00")) if isinstance(raw, str) else raw
        if dt is not None:
            if dt.tzinfo is None:
                from datetime import timezone as _tz
                dt = dt.replace(tzinfo=_tz.utc)
            local = dt.astimezone(INDIA_TZ)
            return local.date().isoformat(), local.strftime("%H:%M")
    except Exception:
        pass
    return "", ""


def _build_appointment_select_step(
    appts: list[dict[str, Any]],
    doc_name_map: dict[str, str],
    state: dict[str, Any],
    language: str,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    options: list[dict[str, Any]] = []
    for i, a in enumerate(appts[:5]):
        appt_id = str(a.get("appointment_id") or a.get("id") or a.get("_id") or "")
        did = str(a.get("doctor_id") or "")
        dname = str(a.get("doctor_name") or doc_name_map.get(did) or "Doctor")
        iso_d, hhmm = _appt_ist_date_time(a)
        when = f"{_format_date_spoken(iso_d)} at {_format_time_12h(hhmm)}" if (iso_d and hhmm) else "Scheduled"
        options.append({
            "id": f"appt_{i}",
            "label": dname,
            "sublabel": when,
            "value": appt_id,
            "doctor_id": did,
            "date": iso_d,
            "time": hhmm,
            "kind": "appointment",
        })
    sel_opt = options[0]
    sugg_id = uuid.uuid4().hex[:10]
    mode = state.get("mode") or "reschedule"
    prompt_key = "select_appt_cancel" if mode == "cancel" else "select_appt_reschedule"
    prompt_text = _tpl(prompt_key, language)
    state.update({
        "stage": "appointment",
        "suggestion_id": sugg_id,
        "selected_id": sel_opt["id"],
        "offered_options": options,
    })
    event = {
        "type": "booking_suggestions",
        "mode": mode,
        "suggestion_id": sugg_id,
        "stage": "appointment",
        "options": options,
        "selected_id": sel_opt["id"],
        "allow_other": False,
        "summary": _build_summary_meta(state),
        "prompt_text": prompt_text,
    }
    return (prompt_text, state, event)


# ---------------------------------------------------------------------------
# Option Builders (Doctor -> Date -> Time -> Confirm)
# ---------------------------------------------------------------------------

async def _build_doctor_step(
    transcript: str,
    state: dict[str, Any],
    language: str,
) -> tuple[str, dict[str, Any], Optional[dict[str, Any]]]:
    doctors = await asyncio.to_thread(_fetch_doctors_sync)
    if not doctors:
        return ("", state, None)

    lower = (transcript or "").lower()
    selected_doc = None

    # 1. Exact or fuzzy match against caller transcript
    best_score = 0.0
    for d in doctors:
        sc = fuzz.WRatio(lower, d["name"].lower())
        if d["name"].lower() in lower:
            selected_doc = d
            break
        if sc > best_score and sc >= 82.0:
            best_score = sc
            selected_doc = d

    # 2. Single specialty/reason match (fast keyword path)
    if selected_doc is None:
        matched_specs = [
            spec for spec, kws in _SPEC_KEYWORDS.items() if any(kw in lower for kw in kws)
        ]
        if matched_specs:
            spec_docs = [
                d for d in doctors
                if any(ms.lower() in d["specialization"].lower() for ms in matched_specs)
            ]
            if len(spec_docs) == 1:
                selected_doc = spec_docs[0]

    # 2b. Semantic Gemini-embedding-2 + Qdrant search (maps symptoms/body parts like "broken ankle", "spine", "bone")
    if selected_doc is None and len(lower) >= 3:
        try:
            from services.semantic_doctor_search import semantic_match_doctor

            sem_doc = await asyncio.to_thread(semantic_match_doctor, transcript)
            if sem_doc:
                matched_in_dir = next((d for d in doctors if d["id"] == sem_doc["id"]), None)
                if matched_in_dir:
                    selected_doc = matched_in_dir
        except Exception:
            pass

    # 3. Earliest availability across the top doctors (concurrent)
    if selected_doc is None:
        today = datetime.now(INDIA_TZ).date()
        avails = await asyncio.gather(
            *(asyncio.to_thread(get_doctor_availability, d["id"], today) for d in doctors[:5]),
            return_exceptions=True,
        )
        for d, av in zip(doctors, avails):
            if isinstance(av, dict) and _extract_hhmm_slots(av):
                selected_doc = d
                break
        if selected_doc is None:
            selected_doc = doctors[0]

    # Put the matched/pre-selected doctor first so it's prominently featured in the popup card
    ordered_docs = list(doctors)
    if selected_doc is not None and selected_doc in ordered_docs:
        ordered_docs.remove(selected_doc)
        ordered_docs.insert(0, selected_doc)

    options = [
        {
            "id": f"doc_{i}",
            "label": d["name"],
            "sublabel": d["specialization"] or "Specialist",
            "value": d["id"],
            "kind": "doctor",
        }
        for i, d in enumerate(ordered_docs[:6])
    ]
    sel_opt = next((o for o in options if o["value"] == selected_doc["id"]), options[0])
    sugg_id = uuid.uuid4().hex[:10]
    sel_label = (
        f"{sel_opt['label']} ({sel_opt['sublabel']})"
        if sel_opt.get("sublabel")
        else sel_opt["label"]
    )
    prompt_text = _tpl("doctor_prompt", language, doctor=sel_label)

    state.update({
        "stage": "doctor",
        "suggestion_id": sugg_id,
        "selected_id": sel_opt["id"],
        "offered_options": options,
    })
    event = {
        "type": "booking_suggestions",
        "mode": state.get("mode") or "book",
        "suggestion_id": sugg_id,
        "stage": "doctor",
        "options": options,
        "selected_id": sel_opt["id"],
        "allow_other": True,
        "summary": _build_summary_meta(state),
        "prompt_text": prompt_text,
    }
    return (prompt_text, state, event)


def _doctor_with_dept(state: dict[str, Any]) -> str:
    name = str(state.get("doctor_name") or "the doctor").strip()
    dept = str(state.get("department") or "").strip()
    if dept and dept.lower() not in name.lower():
        return f"{name} ({dept})"
    return name


async def _build_date_step(
    state: dict[str, Any],
    language: str,
) -> tuple[str, dict[str, Any], Optional[dict[str, Any]]]:
    doc_id = state.get("doctor_id") or ""
    doc_name = _doctor_with_dept(state)
    today = datetime.now(INDIA_TZ).date()
    candidate_dates = [today + timedelta(days=i) for i in range(5)]

    avails = await asyncio.gather(
        *(asyncio.to_thread(get_doctor_availability, doc_id, d) for d in candidate_dates),
        return_exceptions=True,
    )
    options: list[dict[str, Any]] = []
    for d, av in zip(candidate_dates, avails):
        if isinstance(av, dict):
            slots = _extract_hhmm_slots(av)
            if slots:
                options.append({
                    "id": f"date_{len(options)}",
                    "label": _format_date_spoken(d.isoformat()),
                    "sublabel": f"{len(slots)} slots",
                    "value": d.isoformat(),
                    "kind": "date",
                })
        if len(options) >= 5:
            break

    if not options:
        options = [
            {
                "id": f"date_{i}",
                "label": _format_date_spoken(d.isoformat()),
                "sublabel": "Check slots",
                "value": d.isoformat(),
                "kind": "date",
            }
            for i, d in enumerate(candidate_dates[:5])
        ]

    sel_opt = options[0]
    sugg_id = uuid.uuid4().hex[:10]
    prompt_text = _tpl("date_prompt", language, doctor=doc_name, date=sel_opt["label"])

    state.update({
        "stage": "date",
        "suggestion_id": sugg_id,
        "selected_id": sel_opt["id"],
        "offered_options": options,
    })
    event = {
        "type": "booking_suggestions",
        "mode": state.get("mode") or "book",
        "suggestion_id": sugg_id,
        "stage": "date",
        "options": options,
        "selected_id": sel_opt["id"],
        "allow_other": True,
        "summary": _build_summary_meta(state),
        "prompt_text": prompt_text,
    }
    return (prompt_text, state, event)


async def _build_time_step(
    state: dict[str, Any],
    language: str,
    *,
    taken_notice: bool = False,
    custom_notice: str = "",
) -> tuple[str, dict[str, Any], Optional[dict[str, Any]]]:
    doc_id = state.get("doctor_id") or ""
    doc_name = state.get("doctor_name") or "the doctor"
    iso_date = state.get("date") or datetime.now(INDIA_TZ).date().isoformat()
    target_date = date.fromisoformat(iso_date)

    av = await asyncio.to_thread(get_doctor_availability, doc_id, target_date)
    hhmms = _extract_hhmm_slots(av)[:16]
    if not hhmms:
        # No upcoming 30-min slots left on this date -> fall back to next available dates
        state.pop("date", None)
        state.pop("time", None)
        prompt_text, state, ev = await _build_date_step(state, language)
        if custom_notice:
            prompt_text = f"{custom_notice} {prompt_text}"
        return (prompt_text, state, ev)

    options = [
        {
            "id": f"time_{i}",
            "label": _format_time_12h(t),
            "sublabel": _format_slot_range_12h(t, 30),
            "value": t,
            "kind": "time",
        }
        for i, t in enumerate(hhmms)
    ]
    sel_opt = options[0]
    sugg_id = uuid.uuid4().hex[:10]
    if custom_notice:
        prompt_text = custom_notice
    elif taken_notice:
        prompt_text = _tpl("slot_taken", language, next_time=sel_opt["label"])
    else:
        prompt_text = _tpl(
            "time_prompt",
            language,
            doctor=doc_name,
            date=_format_date_spoken(iso_date),
            time=sel_opt["label"],
        )

    state.update({
        "stage": "time",
        "suggestion_id": sugg_id,
        "selected_id": sel_opt["id"],
        "offered_options": options,
    })
    event = {
        "type": "booking_suggestions",
        "mode": state.get("mode") or "book",
        "suggestion_id": sugg_id,
        "stage": "time",
        "options": options,
        "selected_id": sel_opt["id"],
        "allow_other": True,
        "summary": _build_summary_meta(state),
        "prompt_text": prompt_text,
    }
    return (prompt_text, state, event)


async def _build_confirm_step(
    conversation_id: str,
    state: dict[str, Any],
    language: str,
) -> tuple[str, dict[str, Any], Optional[dict[str, Any]]]:
    mode = state.get("mode") or "book"
    doc_id = state.get("doctor_id") or ""
    doc_name = state.get("doctor_name") or "the doctor"
    iso_date = state.get("date") or ""
    hhmm = state.get("time") or ""

    # Verify slot is valid (30-min, in the future) and still free before presenting confirm
    if mode != "cancel":
        ok_slot, reason_key = _validate_slot_request(iso_date, hhmm)
        if not ok_slot:
            state.pop("time", None)
            if reason_key == "past_date":
                state.pop("date", None)
                prompt_text, state, ev = await _build_date_step(state, language)
                return (f"{_tpl('past_date', language)} {prompt_text}", state, ev)
            notice = (
                _tpl("past_time", language, time=_format_time_12h(hhmm), date=_format_date_spoken(iso_date))
                if reason_key == "past_time"
                else _tpl("invalid_slot_interval", language)
            )
            return await _build_time_step(state, language, custom_notice=notice)

        av = await asyncio.to_thread(get_doctor_availability, doc_id, date.fromisoformat(iso_date))
        if hhmm not in _extract_hhmm_slots(av):
            state.pop("time", None)
            return await _build_time_step(state, language, taken_notice=True)

    if mode == "cancel":
        await save_pending_action(
            conversation_id,
            {
                "action": "cancel_appointment",
                "appointment_id": state.get("appointment_id"),
                "doctor_name": doc_name,
                "date": iso_date,
                "time": hhmm,
            },
        )
        options = [
            {"id": "confirm_yes", "label": "Yes, Cancel Appointment", "sublabel": "Confirm cancellation", "value": "yes", "kind": "confirm"},
            {"id": "confirm_cancel", "label": "No, Keep Appointment", "sublabel": "Do not cancel", "value": "no", "kind": "confirm"},
        ]
        prompt_key = "confirm_cancel_prompt"
    elif mode == "reschedule":
        await save_pending_action(
            conversation_id,
            {
                "action": "reschedule_appointment",
                "appointment_id": state.get("appointment_id"),
                "new_date": iso_date,
                "new_time": hhmm,
            },
        )
        options = [
            {"id": "confirm_yes", "label": "Yes, Reschedule", "sublabel": "Confirm new slot", "value": "yes", "kind": "confirm"},
            {"id": "confirm_change", "label": "Change Time", "sublabel": "Pick another slot", "value": "change", "kind": "confirm"},
            {"id": "confirm_cancel", "label": "No, Keep Current", "sublabel": "Cancel reschedule", "value": "no", "kind": "confirm"},
        ]
        prompt_key = "confirm_reschedule_prompt"
    else:
        await save_pending_action(
            conversation_id,
            {
                "action": "book_appointment",
                "doctor_id": doc_id,
                "appointment_date": iso_date,
                "appointment_time": hhmm,
                "department": state.get("department") or "General consultation",
                "reason": state.get("department") or "General consultation",
            },
        )
        options = [
            {"id": "confirm_yes", "label": "Yes, Confirm Booking", "sublabel": "Book this slot", "value": "yes", "kind": "confirm"},
            {"id": "confirm_change", "label": "Change Time", "sublabel": "Pick another slot", "value": "change", "kind": "confirm"},
            {"id": "confirm_cancel", "label": "No, Cancel", "sublabel": "Abort booking", "value": "no", "kind": "confirm"},
        ]
        prompt_key = "confirm_prompt"

    sugg_id = uuid.uuid4().hex[:10]
    prompt_text = _tpl(
        prompt_key,
        language,
        doctor=doc_name,
        date=_format_date_spoken(iso_date) if iso_date else "your scheduled date",
        time=_format_time_12h(hhmm) if hhmm else "your scheduled time",
    )
    state.update({
        "stage": "confirm",
        "suggestion_id": sugg_id,
        "selected_id": "confirm_yes",
        "offered_options": options,
    })
    event = {
        "type": "booking_suggestions",
        "mode": mode,
        "suggestion_id": sugg_id,
        "stage": "confirm",
        "options": options,
        "selected_id": "confirm_yes",
        "allow_other": False,
        "summary": _build_summary_meta(state),
        "prompt_text": prompt_text,
    }
    return (prompt_text, state, event)


# ---------------------------------------------------------------------------
# Helpers for mid-booking resume & option matching
# ---------------------------------------------------------------------------

def format_resume_line(state: dict[str, Any], language: str) -> str:
    parts: list[str] = []
    if state.get("doctor_name"):
        parts.append(str(state["doctor_name"]))
    if state.get("date"):
        parts.append(_format_date_spoken(str(state["date"])))
    if state.get("time"):
        parts.append(_format_time_12h(str(state["time"])))
    summary = " on ".join(parts[:2]) + (f" at {parts[2]}" if len(parts) > 2 else "") if parts else "your appointment"
    return _tpl("resume_line", language, summary=summary)


def rebuild_suggestions_event(state: dict[str, Any]) -> Optional[dict[str, Any]]:
    if not state or not state.get("offered_options"):
        return None
    stage = state.get("stage")
    return {
        "type": "booking_suggestions",
        "mode": state.get("mode") or "book",
        "suggestion_id": state.get("suggestion_id"),
        "stage": stage,
        "options": state.get("offered_options"),
        "selected_id": state.get("selected_id"),
        "allow_other": stage not in ("confirm", "appointment"),
        "summary": _build_summary_meta(state),
        "prompt_text": "",
    }


def _match_doctor_input(text: str, offered: list[dict[str, Any]], directory: list[dict[str, Any]]) -> tuple[Optional[dict[str, Any]], list[str]]:
    lower = " ".join(re.sub(r"[,.;:!?।॥]+", " ", (text or "").lower()).split())
    if not lower:
        return (None, [])

    # 1. Exact/substring match against offered doctor names (with or without "Dr.")
    for opt in offered:
        lbl = opt["label"].lower()
        no_dr = lbl.replace("dr.", "").strip()
        if lbl in lower or (no_dr and no_dr in lower):
            return ({"id": opt["value"], "name": opt["label"], "specialization": opt.get("sublabel", "")}, [])

    # 2. Match by department / specialization / informal specialty keyword (e.g. "With neurology.")
    matched_specs = [
        spec for spec, kws in _SPEC_KEYWORDS.items()
        if any(kw in lower for kw in kws)
    ]
    if matched_specs:
        spec_docs = [
            d for d in directory
            if any(
                ms.lower() in (d.get("specialization") or "").lower()
                or (d.get("specialization") or "").lower() in ms.lower()
                for ms in matched_specs
            )
        ]
        if len(spec_docs) == 1:
            return (spec_docs[0], [])
        if len(spec_docs) >= 2:
            return (None, [spec_docs[0]["name"], spec_docs[1]["name"]])

    # Also check direct sublabel match against offered cards
    for opt in offered:
        sub = (opt.get("sublabel") or "").lower().strip()
        if sub and sub in lower:
            return ({"id": opt["value"], "name": opt["label"], "specialization": opt.get("sublabel", "")}, [])

    # 3. Fuzzy match against directory names
    scored = sorted(
        ((d, fuzz.WRatio(lower, d["name"].lower())) for d in directory),
        key=lambda x: x[1],
        reverse=True,
    )
    if len(scored) >= 2 and scored[0][1] >= 72.0 and (scored[0][1] - scored[1][1]) <= 5.0:
        return (None, [scored[0][0]["name"], scored[1][0]["name"]])
    if scored and scored[0][1] >= 84.0:
        return (scored[0][0], [])

    # 4. Semantic Gemini-embedding-2 + Qdrant vector match (body parts / symptoms -> specialist)
    try:
        from services.semantic_doctor_search import semantic_match_doctor

        sem_doc = semantic_match_doctor(text)
        if sem_doc:
            matched_in_dir = next((d for d in directory if d["id"] == sem_doc["id"]), None)
            if matched_in_dir:
                return (matched_in_dir, [])
    except Exception:
        pass
    return (None, [])


# ---------------------------------------------------------------------------
# Main Turn Handler for Suggestion Booking / Reschedule
# ---------------------------------------------------------------------------

async def handle_booking_suggestion_turn(
    *,
    transcript: str,
    conversation_id: str,
    user_id: Optional[str],
    user_name: str,
    user_email: str,
    user_role: str,
    language: str,
    selection: Optional[dict[str, str]] = None,
) -> Optional[dict[str, Any]]:
    """Handle one booking/reschedule turn deterministically with selectable options.

    Returns ``{"response": str, "events": list[dict]}`` or ``None`` if the turn
    should fall through to the existing LLM CRUD flow.
    """
    if not conversation_id:
        return None

    state = await get_booking_state(conversation_id)
    cleaned = (transcript or "").strip()

    # If a caller is mid-flow (e.g. stuck on an earlier card) and explicitly starts
    # a NEW booking/reschedule/cancel request ("To book an appointment with bone doctor."),
    # cleanly reset the old card and start the fresh request instead of failing match.
    if state is not None and selection is None and cleaned:
        low_new = cleaned.lower()
        looks_like_fresh_start = bool(
            re.search(
                r"\b(book\s+(?:an?\s+)?appointment|book\s+with|schedule\s+(?:an?\s+)?appointment|"
                r"reschedule\s+(?:my\s+)?appointment|cancel\s+(?:my\s+)?appointment)\b",
                low_new,
            )
        )
        if looks_like_fresh_start:
            await clear_booking_state(conversation_id)
            await clear_pending_action(conversation_id)
            state = None

    # Start a new suggestion flow on explicit booking/reschedule/cancel or specialty mention
    if state is None:
        lower = cleaned.lower()
        is_cancel_intent = any(w in lower for w in ("cancel", "रद्द", "कैंसल", "ರದ್ದು", "ಕ್ಯಾನ್ಸಲ್"))
        is_resched = any(w in lower for w in ("reschedule", "postpone", "move my appointment", "change my appointment", "रीशेड्यूल", "ಬದಲಾಯಿಸಿ"))
        is_info_or_avail = bool(
            re.search(r"\b(availab\w*|slots?|timings?|hours?|fees?|cost|price|location|address|which\s+doctors?|list\s+doctors?|what\s+doctors?)\b", lower)
        )
        is_specialty_mention = (
            not is_cancel_intent
            and not is_resched
            and not is_info_or_avail
            and any(kw in lower for kws in _SPEC_KEYWORDS.values() for kw in kws)
        )
        is_book = (
            not is_cancel_intent
            and (
                any(w in lower for w in ("book", "schedule", "make an appointment", "बुक", "ಬುಕ್"))
                or ("ಅಪಾಯಿಂಟ್" in lower and any(w in lower for w in ("ಬೇಕು", "ಬೇಕಾಗಿದೆ", "ಮಾಡಿ", "ನಿಗದಿ")))
                or ("अपॉइंटमेंट" in lower and any(w in lower for w in ("चाहिए", "लेना", "कराना", "करना")))
                or bool(re.search(r"\b(need|want|see|find|looking for)\s+(?:a|an)\s+(?:skin|heart|bone|child|kids|brain|eye|general|family)\s+doctor\b", lower))
                or is_specialty_mention
            )
        )
        if not (is_book or is_resched or is_cancel_intent):
            return None

        # Pre-seed date/time if caller already spoke them in the initial utterance
        now_ist = datetime.now(INDIA_TZ)
        parsed_dt = parse_spoken_datetime(cleaned, now=now_ist)
        past_date_notice = ""
        if _PAST_DATE_WORD_RE.search(cleaned):
            past_date_notice = "I can't book appointments for past dates, so here are the next available options. "
            parsed_dt["date"] = None
            parsed_dt["time"] = None
        elif parsed_dt.get("date"):
            try:
                if date.fromisoformat(parsed_dt["date"]) < now_ist.date():
                    past_date_notice = "I can't book appointments for past dates, so here are the next available options. "
                    parsed_dt["date"] = None
                    parsed_dt["time"] = None
            except ValueError:
                parsed_dt["date"] = None

        if parsed_dt.get("time"):
            check_d = parsed_dt.get("date") or now_ist.date().isoformat()
            ok_slot, reason_key = _validate_slot_request(check_d, parsed_dt["time"], now_ist=now_ist)
            if not ok_slot:
                if reason_key == "past_time":
                    past_date_notice = (
                        _tpl(
                            "past_time",
                            language,
                            time=_format_time_12h(parsed_dt["time"]),
                            date=_format_date_spoken(check_d),
                        )
                        + " "
                    )
                elif reason_key == "invalid_slot_interval":
                    past_date_notice = _tpl("invalid_slot_interval", language) + " "
                parsed_dt["time"] = None

        mode = "cancel" if is_cancel_intent else ("reschedule" if is_resched else "book")
        state = {"mode": mode, "initial_utterance": cleaned[:300]}
        if mode != "cancel":
            if parsed_dt.get("date"):
                state["date"] = parsed_dt["date"]
            if parsed_dt.get("time"):
                state["time"] = parsed_dt["time"]

        if is_cancel_intent and user_id:
            appts = await asyncio.to_thread(get_scheduled_appointments, str(user_id))
            if not appts:
                return {"response": _tpl("no_appts_cancel", language), "events": [{"type": "booking_suggestions_clear"}]}
            docs = await asyncio.to_thread(_fetch_doctors_sync)
            doc_name_map = {d["id"]: d["name"] for d in docs}

            matched_appt = None
            for a in appts:
                did = str(a.get("doctor_id") or "")
                dname = str(a.get("doctor_name") or doc_name_map.get(did) or "")
                dlow = dname.lower()
                no_dr = dlow.replace("dr.", "").strip()
                if dlow and (dlow in lower or (no_dr and no_dr in lower)):
                    matched_appt = a
                    break

            if matched_appt is None and len(appts) > 1:
                prompt_text, state, ev = _build_appointment_select_step(appts, doc_name_map, state, language)
                await save_booking_state(conversation_id, state)
                return {"response": prompt_text, "events": [ev]}

            target_appt = matched_appt or appts[0]
            target_doc_id = str(target_appt.get("doctor_id") or "")
            iso_d, hhmm = _appt_ist_date_time(target_appt)
            state["appointment_id"] = str(target_appt.get("appointment_id") or target_appt.get("id") or target_appt.get("_id") or "")
            state["doctor_id"] = target_doc_id
            state["doctor_name"] = str(target_appt.get("doctor_name") or doc_name_map.get(target_doc_id) or "your doctor")
            state["date"] = iso_d
            state["time"] = hhmm
            prompt_text, state, ev = await _build_confirm_step(conversation_id, state, language)
            await save_booking_state(conversation_id, state)
            return {"response": prompt_text, "events": [ev] if ev else []}

        if is_resched and user_id:
            appts = await asyncio.to_thread(get_scheduled_appointments, str(user_id))
            if not appts:
                return {"response": _tpl("no_appts_reschedule", language), "events": [{"type": "booking_suggestions_clear"}]}
            docs = await asyncio.to_thread(_fetch_doctors_sync)
            doc_name_map = {d["id"]: d["name"] for d in docs}

            # Prefer an appointment matching a doctor named in the utterance
            matched_appt = None
            for a in appts:
                did = str(a.get("doctor_id") or "")
                dname = str(a.get("doctor_name") or doc_name_map.get(did) or "")
                dlow = dname.lower()
                no_dr = dlow.replace("dr.", "").strip()
                if dlow and (dlow in lower or (no_dr and no_dr in lower)):
                    matched_appt = a
                    break

            if matched_appt is None and len(appts) > 1:
                prompt_text, state, ev = _build_appointment_select_step(appts, doc_name_map, state, language)
                await save_booking_state(conversation_id, state)
                return {"response": prompt_text, "events": [ev]}

            target_appt = matched_appt or appts[0]
            target_doc_id = str(target_appt.get("doctor_id") or "")
            state["appointment_id"] = str(target_appt.get("appointment_id") or target_appt.get("id") or target_appt.get("_id") or "")
            state["doctor_id"] = target_doc_id
            state["doctor_name"] = str(target_appt.get("doctor_name") or doc_name_map.get(target_doc_id) or "your doctor")
            try:
                if state.get("date") and state.get("time"):
                    prompt_text, state, ev = await asyncio.wait_for(
                        _build_confirm_step(conversation_id, state, language),
                        timeout=SUGGESTION_BUILD_TIMEOUT_S,
                    )
                elif state.get("date"):
                    prompt_text, state, ev = await asyncio.wait_for(
                        _build_time_step(state, language),
                        timeout=SUGGESTION_BUILD_TIMEOUT_S,
                    )
                else:
                    prompt_text, state, ev = await asyncio.wait_for(
                        _build_date_step(state, language),
                        timeout=SUGGESTION_BUILD_TIMEOUT_S,
                    )
            except Exception:
                return None
            if past_date_notice:
                prompt_text = past_date_notice + prompt_text
            await save_booking_state(conversation_id, state)
            return {"response": prompt_text, "events": [ev] if ev else []}

        # Pre-match explicit doctor name if the caller already named one (e.g. "Book with Dr. Sarah Johnson tomorrow at 10 AM")
        missing_doc_notice = ""
        try:
            docs = await asyncio.to_thread(_fetch_doctors_sync)
            matched_doc = None
            lower_cleaned = cleaned.lower()
            for d in docs:
                full_name = (d.get("name") or "").lower()
                no_dr = full_name.replace("dr.", "").strip()
                if full_name and (full_name in lower_cleaned or (no_dr and no_dr in lower_cleaned)):
                    matched_doc = d
                    break

            if matched_doc:
                state["doctor_id"] = matched_doc["id"]
                state["doctor_name"] = matched_doc["name"]
                state["department"] = matched_doc.get("specialization") or ""
                if state.get("date") and state.get("time"):
                    prompt_text, state, ev = await asyncio.wait_for(
                        _build_confirm_step(conversation_id, state, language),
                        timeout=SUGGESTION_BUILD_TIMEOUT_S,
                    )
                elif state.get("date"):
                    prompt_text, state, ev = await asyncio.wait_for(
                        _build_time_step(state, language),
                        timeout=SUGGESTION_BUILD_TIMEOUT_S,
                    )
                else:
                    prompt_text, state, ev = await asyncio.wait_for(
                        _build_date_step(state, language),
                        timeout=SUGGESTION_BUILD_TIMEOUT_S,
                    )
                if ev:
                    if past_date_notice:
                        prompt_text = past_date_notice + prompt_text
                    await save_booking_state(conversation_id, state)
                    return {"response": prompt_text, "events": [ev]}
            else:
                dr_m = _EXPLICIT_DR_NAME_RE.search(cleaned)
                if dr_m:
                    raw_tokens = dr_m.group(1).strip().split()
                    while len(raw_tokens) > 1 and raw_tokens[-1].lower() in _DR_NAME_STOPWORDS:
                        raw_tokens.pop()
                    if raw_tokens and raw_tokens[0].lower() not in _DR_NAME_STOPWORDS:
                        requested_dr = f"Dr. {' '.join(raw_tokens).title()}"
                        missing_doc_notice = f"We don't have a {requested_dr} at our hospital. "
        except Exception:
            pass

        try:
            prompt_text, state, ev = await asyncio.wait_for(
                _build_doctor_step(cleaned, state, language),
                timeout=SUGGESTION_BUILD_TIMEOUT_S,
            )
        except Exception:
            return None
        if not ev:
            return None
        if missing_doc_notice or past_date_notice:
            prompt_text = f"{missing_doc_notice}{past_date_notice}{prompt_text}"
        await save_booking_state(conversation_id, state)
        return {"response": prompt_text, "events": [ev]}

    # Active booking_state exists:
    stage = state.get("stage") or "doctor"
    offered = state.get("offered_options") or []
    events: list[dict[str, Any]] = []

    # 1. Explicit UI selection event (validate suggestion_id + option_id)
    chosen_opt: Optional[dict[str, Any]] = None
    if selection:
        if selection.get("suggestion_id") != state.get("suggestion_id"):
            return None
        opt_id = selection.get("option_id")
        chosen_opt = next((o for o in offered if o.get("id") == opt_id), None)
        if chosen_opt is None:
            return {"response": _tpl("unresolved", language), "events": [rebuild_suggestions_event(state)]}

    # 1b. Spoken/typed abort from any active stage (e.g. "Never mind, cancel that.")
    if chosen_opt is None and stage != "confirm" and classify_confirmation(cleaned) == "negative":
        await clear_booking_state(conversation_id)
        await clear_pending_action(conversation_id)
        return {
            "response": _tpl("cancelled_ok", language),
            "events": [{"type": "booking_suggestions_clear"}],
        }

    # 2. Spoken/typed "Other"
    if chosen_opt is None and _OTHER_RE.match(cleaned):
        key = f"other_{stage}" if stage in ("doctor", "date", "time") else "other_time"
        ev = rebuild_suggestions_event(state)
        return {"response": _tpl(key, language), "events": [ev] if ev else []}

    # 3. Ordinal match ("first", "second", ...)
    if chosen_opt is None:
        norm_ord = " ".join(cleaned.lower().rstrip(".,!?").split())
        if norm_ord in _ORDINALS:
            idx = _ORDINALS[norm_ord]
            if 0 <= idx < len(offered):
                chosen_opt = offered[idx]

    # 4. Mid-booking info question (only when not an explicit UI tap)
    if chosen_opt is None and is_mid_booking_info_question(cleaned):
        if _DOCTOR_INFO_RE.search(cleaned) and state.get("doctor_id"):
            docs = await asyncio.to_thread(_fetch_doctors_sync)
            doc = next((d for d in docs if d["id"] == state.get("doctor_id")), None)
            if doc:
                qual = doc.get("qualification") or doc.get("specialization") or "a qualified specialist"
                exp = f" with {doc['experience']} years of experience" if doc.get("experience") else ""
                info_ans = f"{doc['name']} is in {doc.get('specialization') or 'our hospital'} ({qual}{exp})."
                resume = format_resume_line(state, language)
                ev = rebuild_suggestions_event(state)
                return {"response": f"{info_ans} {resume}", "events": [ev] if ev else []}
        # Signal orchestrator to run normal RAG and append resume_line + re-emit suggestions
        return {"mid_booking_rag": True, "booking_state": state}

    # 5. Stage-specific resolution
    if stage == "appointment":
        if chosen_opt is None:
            lower_c = cleaned.lower()
            for opt in offered:
                if opt["label"].lower() in lower_c:
                    chosen_opt = opt
                    break
            if chosen_opt is None and classify_confirmation(cleaned) == "affirmative" and state.get("selected_id"):
                chosen_opt = next((o for o in offered if o["id"] == state["selected_id"]), offered[0])
            if chosen_opt is None:
                ev = rebuild_suggestions_event(state)
                return {"response": _tpl("unresolved", language), "events": [ev] if ev else []}

        state["appointment_id"] = chosen_opt["value"]
        state["doctor_id"] = chosen_opt.get("doctor_id") or ""
        state["doctor_name"] = chosen_opt["label"]
        if state.get("mode") == "cancel":
            state["date"] = chosen_opt.get("date") or ""
            state["time"] = chosen_opt.get("time") or ""
            prompt_text, state, ev = await _build_confirm_step(conversation_id, state, language)
            await save_booking_state(conversation_id, state)
            return {"response": prompt_text, "events": [ev] if ev else []}

        try:
            if state.get("date") and state.get("time"):
                prompt_text, state, ev = await asyncio.wait_for(_build_confirm_step(conversation_id, state, language), timeout=SUGGESTION_BUILD_TIMEOUT_S)
            elif state.get("date"):
                prompt_text, state, ev = await asyncio.wait_for(_build_time_step(state, language), timeout=SUGGESTION_BUILD_TIMEOUT_S)
            else:
                prompt_text, state, ev = await asyncio.wait_for(_build_date_step(state, language), timeout=SUGGESTION_BUILD_TIMEOUT_S)
        except Exception:
            await clear_booking_state(conversation_id)
            return None
        await save_booking_state(conversation_id, state)
        return {"response": prompt_text, "events": [ev] if ev else []}

    if stage == "doctor":
        if chosen_opt is None:
            docs = await asyncio.to_thread(_fetch_doctors_sync)
            matched_doc, amb = await asyncio.to_thread(_match_doctor_input, cleaned, offered, docs)
            if amb:
                ev = rebuild_suggestions_event(state)
                return {
                    "response": _tpl("ambiguous_doctor", language, d1=amb[0], d2=amb[1]),
                    "events": [ev] if ev else [],
                }
            if matched_doc:
                state["doctor_id"] = matched_doc["id"]
                state["doctor_name"] = matched_doc["name"]
                state["department"] = matched_doc.get("specialization") or ""
            elif classify_confirmation(cleaned) == "affirmative" and state.get("selected_id"):
                chosen_opt = next((o for o in offered if o["id"] == state["selected_id"]), offered[0])
            else:
                ev = rebuild_suggestions_event(state)
                return {"response": _tpl("unresolved", language), "events": [ev] if ev else []}

        if chosen_opt is not None:
            state["doctor_id"] = chosen_opt["value"]
            state["doctor_name"] = chosen_opt["label"]
            state["department"] = chosen_opt.get("sublabel") or ""

        # Advance to date (or time if date already pre-parsed)
        try:
            if state.get("date"):
                prompt_text, state, ev = await asyncio.wait_for(_build_time_step(state, language), timeout=SUGGESTION_BUILD_TIMEOUT_S)
            else:
                prompt_text, state, ev = await asyncio.wait_for(_build_date_step(state, language), timeout=SUGGESTION_BUILD_TIMEOUT_S)
        except Exception:
            await clear_booking_state(conversation_id)
            return None
        await save_booking_state(conversation_id, state)
        return {"response": prompt_text, "events": [ev] if ev else []}

    if stage == "date":
        now_ist = datetime.now(INDIA_TZ)
        date_stage_notice = ""
        if chosen_opt is None:
            if _PAST_DATE_WORD_RE.search(cleaned):
                ev = rebuild_suggestions_event(state)
                return {"response": _tpl("past_date", language), "events": [ev] if ev else []}
            parsed_dt = parse_spoken_datetime(cleaned, now=now_ist)
            if parsed_dt.get("date"):
                ok_d, _ = _validate_slot_request(parsed_dt["date"], None, now_ist=now_ist)
                if not ok_d:
                    ev = rebuild_suggestions_event(state)
                    return {"response": _tpl("past_date", language), "events": [ev] if ev else []}
                state["date"] = parsed_dt["date"]
                if parsed_dt.get("time"):
                    ok_t, reason_t = _validate_slot_request(parsed_dt["date"], parsed_dt["time"], now_ist=now_ist)
                    if ok_t:
                        state["time"] = parsed_dt["time"]
                    else:
                        state.pop("time", None)
                        date_stage_notice = (
                            _tpl(
                                "past_time",
                                language,
                                time=_format_time_12h(parsed_dt["time"]),
                                date=_format_date_spoken(parsed_dt["date"]),
                            )
                            if reason_t == "past_time"
                            else _tpl("invalid_slot_interval", language)
                        )
            elif classify_confirmation(cleaned) == "affirmative" and state.get("selected_id"):
                chosen_opt = next((o for o in offered if o["id"] == state["selected_id"]), offered[0])
            else:
                ev = rebuild_suggestions_event(state)
                return {"response": _tpl("unresolved", language), "events": [ev] if ev else []}

        if chosen_opt is not None:
            state["date"] = chosen_opt["value"]

        try:
            if state.get("time"):
                prompt_text, state, ev = await asyncio.wait_for(
                    _build_confirm_step(conversation_id, state, language),
                    timeout=SUGGESTION_BUILD_TIMEOUT_S,
                )
            else:
                prompt_text, state, ev = await asyncio.wait_for(
                    _build_time_step(state, language, custom_notice=date_stage_notice),
                    timeout=SUGGESTION_BUILD_TIMEOUT_S,
                )
        except Exception:
            await clear_booking_state(conversation_id)
            return None
        await save_booking_state(conversation_id, state)
        return {"response": prompt_text, "events": [ev] if ev else []}

    if stage == "time":
        now_ist = datetime.now(INDIA_TZ)
        if chosen_opt is None:
            parsed_dt = parse_spoken_datetime(cleaned, now=now_ist)
            if parsed_dt.get("time"):
                check_d = state.get("date") or now_ist.date().isoformat()
                ok_t, reason_t = _validate_slot_request(check_d, parsed_dt["time"], now_ist=now_ist)
                if not ok_t:
                    notice = (
                        _tpl(
                            "past_time",
                            language,
                            time=_format_time_12h(parsed_dt["time"]),
                            date=_format_date_spoken(check_d),
                        )
                        if reason_t == "past_time"
                        else _tpl("invalid_slot_interval", language)
                    )
                    prompt_text, state, ev = await asyncio.wait_for(
                        _build_time_step(state, language, custom_notice=notice),
                        timeout=SUGGESTION_BUILD_TIMEOUT_S,
                    )
                    await save_booking_state(conversation_id, state)
                    return {"response": prompt_text, "events": [ev] if ev else []}
                state["time"] = parsed_dt["time"]
            elif classify_confirmation(cleaned) == "affirmative" and state.get("selected_id"):
                chosen_opt = next((o for o in offered if o["id"] == state["selected_id"]), offered[0])
            else:
                ev = rebuild_suggestions_event(state)
                return {"response": _tpl("unresolved", language), "events": [ev] if ev else []}

        if chosen_opt is not None:
            state["time"] = chosen_opt["value"]

        try:
            prompt_text, state, ev = await asyncio.wait_for(
                _build_confirm_step(conversation_id, state, language),
                timeout=SUGGESTION_BUILD_TIMEOUT_S,
            )
        except Exception:
            await clear_booking_state(conversation_id)
            return None
        await save_booking_state(conversation_id, state)
        return {"response": prompt_text, "events": [ev] if ev else []}

    if stage == "confirm":
        if chosen_opt is not None:
            val = chosen_opt.get("value")
            conf_kind = "affirmative" if val == "yes" else ("correction" if val == "change" else "negative")
        else:
            conf_kind = "correction" if _CHANGE_RE.search(cleaned) else classify_confirmation(cleaned)

        if conf_kind == "negative":
            mode = state.get("mode") or "book"
            await clear_booking_state(conversation_id)
            await clear_pending_action(conversation_id)
            cancel_msg_key = "kept_appointment_ok" if mode in ("cancel", "reschedule") else "cancelled_ok"
            return {
                "response": _tpl(cancel_msg_key, language),
                "events": [{"type": "booking_suggestions_clear"}],
            }

        if conf_kind == "correction" and state.get("mode") != "cancel":
            parsed_dt = parse_spoken_datetime(cleaned, now=datetime.now(INDIA_TZ))
            if parsed_dt.get("date"):
                state["date"] = parsed_dt["date"]
            if parsed_dt.get("time"):
                state["time"] = parsed_dt["time"]
                prompt_text, state, ev = await _build_confirm_step(conversation_id, state, language)
            else:
                state.pop("time", None)
                prompt_text, state, ev = await _build_time_step(state, language)
            await save_booking_state(conversation_id, state)
            return {"response": prompt_text, "events": [ev] if ev else []}

        if conf_kind == "affirmative":
            pending = await get_pending_action(conversation_id)
            if not pending:
                prompt_text, state, ev = await _build_confirm_step(conversation_id, state, language)
                await save_booking_state(conversation_id, state)
                return {"response": prompt_text, "events": [ev] if ev else []}

            mode = state.get("mode") or "book"
            doc_id = state.get("doctor_id") or ""
            iso_date = state.get("date") or ""
            hhmm = state.get("time") or ""
            try:
                if mode == "cancel":
                    await asyncio.to_thread(
                        cancel_appointment_record,
                        appointment_id=str(state.get("appointment_id") or ""),
                        user_id=str(user_id),
                        role=user_role,
                    )
                    resp = _tpl(
                        "appointment_cancelled_ok",
                        language,
                        doctor=state.get("doctor_name") or "your doctor",
                        date=_format_date_spoken(iso_date) if iso_date else "your scheduled date",
                        time=_format_time_12h(hhmm) if hhmm else "your scheduled time",
                    )
                elif mode == "reschedule":
                    parsed_start = parse_local_datetime(iso_date, hhmm)
                    await asyncio.to_thread(
                        reschedule_appointment_record,
                        appointment_id=str(state.get("appointment_id") or ""),
                        new_start=parsed_start,
                        user_id=str(user_id),
                        role=user_role,
                    )
                    resp = _tpl("rescheduled_ok", language, date=_format_date_spoken(iso_date), time=_format_time_12h(hhmm))
                else:
                    parsed_start = parse_local_datetime(iso_date, hhmm)
                    payload = AppointmentCreate(
                        doctor_id=doc_id,
                        service=state.get("department") or "General consultation",
                        appointment_start=parsed_start,
                        reason=state.get("department") or "General consultation",
                    )
                    created = await asyncio.to_thread(
                        create_appointment_record,
                        payload=payload,
                        user_id=str(user_id),
                        customer_name=user_name or "Patient",
                        customer_email=user_email or "",
                    )
                    created_id = str((created or {}).get("appointment_id") or "")
                    if created_id:
                        schedule_intake_summary(
                            appointment_id=created_id,
                            user_id=str(user_id) if user_id else None,
                            conversation_id=conversation_id,
                            department=state.get("department") or "General consultation",
                            reason=state.get("initial_utterance") or state.get("department") or "",
                            initial_utterance=state.get("initial_utterance") or "",
                            doctor_name=state.get("doctor_name") or "",
                        )
                    resp = _tpl(
                        "booked_ok",
                        language,
                        doctor=state.get("doctor_name") or "the doctor",
                        date=_format_date_spoken(iso_date),
                        time=_format_time_12h(hhmm),
                    )
                await clear_booking_state(conversation_id)
                await clear_pending_action(conversation_id)
                return {"response": resp, "events": [{"type": "booking_suggestions_clear"}]}
            except HTTPException as exc:
                detail_str = str(exc.detail or "")
                if exc.status_code == 409 and "with this doctor on" not in detail_str.lower():
                    # Slot taken between selection and confirm (or overlapping time) -> offer fresh time options
                    prompt_text, state, ev = await _build_time_step(state, language, taken_notice=True)
                    if "you already have" in detail_str.lower():
                        prompt_text = f"{detail_str}. {prompt_text}"
                    await save_booking_state(conversation_id, state)
                    return {"response": prompt_text, "events": [ev] if ev else []}
                await clear_booking_state(conversation_id)
                await clear_pending_action(conversation_id)
                return {
                    "response": detail_str or _tpl("unresolved", language),
                    "events": [{"type": "booking_suggestions_clear"}],
                }

        ev = rebuild_suggestions_event(state)
        return {"response": _tpl("unresolved", language), "events": [ev] if ev else []}

    return None

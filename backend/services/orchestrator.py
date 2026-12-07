"""LangGraph orchestrator for one receptionist turn.

Workflow (per turn):

    START -> load_memory -> decide_route
                |--- appointment --> appointment_node --> END
                `--- rag --> retrieve_rag -> build_context -> generate --> END

- ``load_memory``    recent messages (MongoDB checkpointer thread state,
                     seeded from ``conversation_messages``), the user's
                     rolling summary, long-term facts, and optional
                     semantic snippets from Qdrant.
- ``decide_route``   existing appointment keyword + active-stage routing.
- ``appointment_node`` existing appointment agent + canned reply ladder.
- ``retrieve_rag``   existing business RAG retrieval.
- ``build_context``  token-budgeted assembly (never the full history).
- ``generate``       Groq ``openai/gpt-oss-120b`` with history + memory.

Short-term state is persisted with the MongoDB checkpointer keyed by
``conversation_id`` (thread_id), so a session can be resumed and the
memory layer can inspect it.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any, Optional, TypedDict

from langgraph.graph import END, START, StateGraph

from config import (
    MEMORY_CONTEXT_TOKEN_BUDGET,
    MEMORY_ENABLED,
    MEMORY_MONGO_TIMEOUT_MS,
    MEMORY_RECENT_MESSAGES,
    MEMORY_SEARCH_TIMEOUT_MS,
    QDRANT_SEARCH_TIMEOUT_MS,
    RAG_DEFAULT_BUSINESS_ID,
    RAG_EMBEDDING_TIMEOUT_MS,
)
from services.appointment_agent import (
    get_appointment_state,
    process_appointment_message,
)
from services.chat import generate_response, stream_response
from services.conversation_memory import get_conversation_history
from services.memory import semantic as semantic_memory
from services.memory.context_builder import build_context
from services.memory.stores import (
    get_cached_user_memory,
    get_user_facts,
    get_user_summary,
)
from services.perf_metrics import (
    add_metric,
    get_turn_metrics,
    reset_turn_metrics,
    start_turn_metrics,
)
from services.rag import get_cached_faq_answer, retrieve_business_context, set_cached_faq_answer

logger = logging.getLogger(__name__)

DEFAULT_LANGUAGE = "en-IN"

APPOINTMENT_ACTIVE_STAGES = [
    "collecting_details",
    "ready_for_availability",
    "awaiting_doctor_selection",
    "awaiting_time_selection",
    "awaiting_confirmation",
    "awaiting_appointment_selection",
    "awaiting_cancel_confirmation",
    "awaiting_reschedule_selection",
    "awaiting_reschedule_date",
    "awaiting_reschedule_time_selection",
    "awaiting_reschedule_confirmation",
]

APPOINTMENT_KEYWORDS = [
    "book an appointment",
    "book appointment",
    "schedule an appointment",
    "schedule appointment",
    "make an appointment",
    "want an appointment",
    "need an appointment",
    "see a doctor",
    "consult a doctor",
    # Cancellation requests
    "cancel appointment",
    "cancel my appointment",
    "cancel the appointment",
    "cancel booking",
    "cancel my booking",
    "want to cancel",
    "need to cancel",
    "i would like to cancel",
    # Rescheduling requests
    "reschedule appointment",
    "reschedule my appointment",
    "change my appointment",
    "change my booking",
    "postpone my appointment",
    "reschedule my booking",
    "i want to reschedule",
    "i need to reschedule",
    "i would like to reschedule",
    "i'd like to reschedule",
    "change appointment date",
    "change appointment time",
    "change my appointment date",
    "change my appointment time",
    "move my appointment",
    "change my booking date",
]


class TurnState(TypedDict, total=False):
    # Inputs
    user_id: str
    user_role: str
    conversation_id: str
    language: str
    language_name: str
    transcript: str
    user_name: str
    user_email: str
    # Memory layer
    messages: list[dict]
    summary: str
    facts: list[str]
    semantic_snippets: list[str]
    # Routing / context
    route: str
    rag_context: str
    memory_context: str
    history: list[dict]
    clarification_question: str
    selection: Optional[dict[str, str]]
    resume_booking_line: str
    ui_events: list[dict]
    use_popup: bool
    escalation_priority: str
    escalation_reason: str
    # Outputs
    response: str
    reply_language: str


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def is_appointment_request(transcript: str) -> bool:
    message = transcript.lower()
    return any(keyword in message for keyword in APPOINTMENT_KEYWORDS)


def _append_exchange(
    messages: list[dict] | None,
    user_text: str,
    ai_text: str,
) -> list[dict]:
    """Append the completed exchange, keeping the newest window."""
    out = [dict(m) for m in (messages or [])]
    out.append({"role": "user", "content": user_text})
    out.append({"role": "assistant", "content": ai_text})
    if len(out) > MEMORY_RECENT_MESSAGES:
        out = out[-MEMORY_RECENT_MESSAGES:]
    return out


def _format_appointment_reply(appointment_state, extracted) -> str:
    """Canned reply ladder (moved verbatim from api/voice.py)."""
    if extracted.clarification_needed:
        return extracted.clarification_needed

    if appointment_state.stage == "collecting_details":
        if (
            not appointment_state.service
            and not appointment_state.appointment_date
        ):
            return (
                "Which department would you like to consult, "
                "and on which date would you like the appointment?"
            )
        if not appointment_state.service:
            return "Which department would you like to consult?"
        return "On which date would you like the appointment?"

    if appointment_state.stage == "awaiting_confirmation":
        if extracted.confirmation is True:
            return (
                "Thank you. I have received your confirmation, "
                "but the appointment booking functionality is "
                "not connected yet. Your appointment has not "
                "been booked."
            )
        if extracted.confirmation is False:
            return (
                "No problem. I haven't booked the appointment. "
                "Would you like to choose a different time?"
            )
        return "Would you like me to confirm this appointment?"

    if appointment_state.stage == "cancelled":
        return "Your appointment has been cancelled successfully."

    if appointment_state.stage == "rescheduled":
        return "Your appointment has been successfully rescheduled."

    return (
        "I'm processing your appointment request. "
        "Could you please provide the requested details?"
    )


# ------------------------------------------------------------------
# Nodes
# ------------------------------------------------------------------

async def load_memory(state: TurnState) -> dict:
    """Load short-term history, summary, facts and semantic snippets."""
    if not MEMORY_ENABLED:
        return {
            "messages": [],
            "summary": "",
            "facts": [],
            "semantic_snippets": [],
        }

    user_id = str(state.get("user_id") or "")
    conversation_id = str(state.get("conversation_id") or "")
    transcript = (state.get("transcript") or "").strip()

    # Short-term: checkpointer state if present, else seed from Mongo.
    prior = state.get("messages") or []
    if not prior:
        t_hist = time.perf_counter()
        try:
            rows = await asyncio.to_thread(
                get_conversation_history,
                conversation_id,
                user_id,
                MEMORY_RECENT_MESSAGES + 2,
            )
            prior = [
                {
                    "role": row.get("role"),
                    "content": row.get("content"),
                }
                for row in rows
                if row.get("role") in ("user", "assistant")
                and row.get("content")
            ]
        except Exception as error:
            logger.warning("memory seed failed: %r", error)
            prior = []
        finally:
            add_metric("mongo_ms", (time.perf_counter() - t_hist) * 1000.0)

    history = [dict(m) for m in prior]

    # The current transcript may already be persisted (voice.py saves
    # the user message before the turn) - do not show it twice.
    if (
        history
        and history[-1].get("role") == "user"
        and str(history[-1].get("content") or "").strip() == transcript
    ):
        history = history[:-1]

    if len(history) > MEMORY_RECENT_MESSAGES:
        history = history[-MEMORY_RECENT_MESSAGES:]

    # Rolling summary + long-term facts + optional semantic retrieval.
    # Use login-preloaded cache first (0ms), falling back to bounded MongoDB
    # reads only on a cold cache miss.
    memory_tasks: list[tuple[str, asyncio.Task]] = []
    cached_mem = get_cached_user_memory(user_id) if MEMORY_ENABLED else None

    if MEMORY_ENABLED and cached_mem is None:
        mongo_timeout = MEMORY_MONGO_TIMEOUT_MS / 1000.0
        # Summary (cross-session, keyed by user).
        summary_task = asyncio.create_task(asyncio.wait_for(
            asyncio.to_thread(get_user_summary, user_id),
            timeout=mongo_timeout,
        ))
        memory_tasks.append(("summary", summary_task))

        # Long-term facts (cross-session, keyed by user).
        facts_task = asyncio.create_task(asyncio.wait_for(
            asyncio.to_thread(get_user_facts, user_id),
            timeout=mongo_timeout,
        ))
        memory_tasks.append(("facts", facts_task))

    # Optional semantic retrieval over this user's past exchanges.
    # Hard-capped: a slow/unreachable Qdrant or Gemini must never stall
    # the live turn - on timeout the turn proceeds without snippets.
    # Exact social messages ("Hello", "Thanks", ...) never benefit from
    # recall, so skip the network round-trip entirely for them.
    snippets: list[str] = []
    if (
        transcript
        and semantic_memory.semantic_enabled()
        and not _is_simple_social_message(transcript)
        and _fast_route(transcript) not in ("crud", "appointment")
    ):
        async def _run_semantic():
            m = get_turn_metrics()
            shared_task = getattr(m, "shared_embed_task", None) if m is not None else None
            if shared_task is not None:
                vec = await asyncio.wait_for(
                    asyncio.shield(shared_task),
                    timeout=RAG_EMBEDDING_TIMEOUT_MS / 1000.0,
                )
            else:
                from services.embeddings import embed_query_cached
                vec = await asyncio.wait_for(
                    asyncio.to_thread(embed_query_cached, transcript),
                    timeout=RAG_EMBEDDING_TIMEOUT_MS / 1000.0,
                )
            t_q0 = time.perf_counter()
            try:
                return await asyncio.wait_for(
                    semantic_memory.async_search_relevant(
                        user_id,
                        transcript,
                        query_vector=vec,
                    ),
                    timeout=MEMORY_SEARCH_TIMEOUT_MS / 1000.0,
                )
            finally:
                add_metric("memory_search_ms", (time.perf_counter() - t_q0) * 1000.0)

        semantic_task = asyncio.create_task(_run_semantic())
        memory_tasks.append(("semantic", semantic_task))

    # Await all started tasks concurrently, capturing exceptions per-task.
    results: dict[str, Any] = {}
    for name, task in memory_tasks:
        t_one = time.perf_counter()
        try:
            results[name] = await task
            elapsed = (time.perf_counter() - t_one) * 1000.0
            if name in ("summary", "facts"):
                add_metric("mongo_ms", elapsed)
        except Exception as error:  # noqa: BLE001
            elapsed = (time.perf_counter() - t_one) * 1000.0
            if name == "semantic":
                m = get_turn_metrics()
                if m is not None and isinstance(error, (TimeoutError, asyncio.TimeoutError)):
                    m.memory_search_timed_out = True
            elif name in ("summary", "facts"):
                add_metric("mongo_ms", elapsed)
            logger.warning("%s search failed: %r", name, error)
            results[name] = [] if name != "summary" else ""

    snippets = results.get("semantic", []) or []
    if cached_mem is not None:
        summary = cached_mem.get("summary", "") or ""
        facts = cached_mem.get("facts", []) or []
    else:
        summary = results.get("summary", "") or ""
        facts = results.get("facts", []) or []

    return {
        "messages": history,
        "summary": summary,
        "facts": facts,
        "semantic_snippets": snippets,
    }


import random
from datetime import datetime
from zoneinfo import ZoneInfo

from services.booking_suggestions import (
    _DOCTOR_INFO_RE,
    format_resume_line,
    get_booking_state,
    handle_booking_suggestion_turn,
    is_mid_booking_info_question,
    rebuild_suggestions_event,
)
from services.crud_tools import (
    detect_crud_sub_intent,
    get_pending_action,
    run_crud_agent_turn,
    try_deterministic_availability,
)
from services.emergency_contacts import (
    build_escalation_speech,
    detect_emergency_or_handoff,
    get_emergency_contacts,
    log_escalation,
)

INDIA_TZ = ZoneInfo("Asia/Kolkata")

SOCIAL_REPLIES: dict[str, dict[str, list[str]]] = {
    "greeting": {
        "en-IN": [
            "Hello! How can I assist you with our hospital services or appointments today?",
            "Hi there! Welcome to the hospital reception. How may I help you?",
        ],
        "hi-IN": [
            "नमस्ते! मैं अस्पताल की सेवाओं या अपॉइंटमेंट में आपकी कैसे मदद कर सकती हूँ?",
            "नमस्कार! आपका स्वागत है। बताइए, मैं आपकी क्या सहायता कर सकती हूँ?",
        ],
        "kn-IN": [
            "ನಮಸ್ಕಾರ! ಆಸ್ಪತ್ರೆಯ ಸೇವೆಗಳು ಅಥವಾ ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬಗ್ಗೆ ನಾನು ನಿಮಗೆ ಹೇಗೆ ಸಹಾಯ ಮಾಡಲಿ?",
            "ಹಲೋ! ಆಸ್ಪತ್ರೆಯ ಸ್ವಾಗತ ಕೇಂದ್ರಕ್ಕೆ ಸ್ವಾಗತ. ನಾನು ನಿಮಗೆ ಏನು ಸಹಾಯ ಮಾಡಲಿ?",
        ],
    },
    "thanks": {
        "en-IN": [
            "You're welcome! Let me know if there is anything else I can help you with.",
            "Happy to help! Feel free to ask if you need anything else.",
        ],
        "hi-IN": [
            "आपका स्वागत है! अगर आपको और कोई सहायता चाहिए तो बताइए।",
            "खुशी हुई मदद करके! कुछ और पूछना हो तो बताइए।",
        ],
        "kn-IN": [
            "ಧನ್ಯವಾದಗಳು! ನಿಮಗೆ ಬೇರೆ ಏನಾದರೂ ಸಹಾಯ ಬೇಕಾದರೆ ತಿಳಿಸಿ.",
            "ಸಂತೋಷ! ಇನ್ನೇನಾದರೂ ಸಹಾಯ ಬೇಕಿದ್ದರೆ ಕೇಳಿ.",
        ],
    },
    "bye": {
        "en-IN": [
            "Goodbye! Take care and have a great day.",
            "Thank you for calling. Have a wonderful day ahead!",
        ],
        "hi-IN": [
            "अलविदा! अपना ध्यान रखें और आपका दिन शुभ हो।",
            "कॉल करने के लिए धन्यवाद। आपका दिन शुभ हो!",
        ],
        "kn-IN": [
            "ಹೋಗಿ ಬನ್ನಿ! ನಿಮ್ಮ ಆರೋಗ್ಯದ ಕಾಳಜಿ ವಹಿಸಿ, ಶುಭ ದಿನ.",
            "ಕರೆ ಮಾಡಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು. ನಿಮಗೆ ಶುಭ ದಿನವಾಗಲಿ!",
        ],
    },
}

_SOCIAL_EXACT_MAP: dict[str, str] = {
    # Greetings
    "hello": "greeting", "hi": "greeting", "hey": "greeting",
    "hi there": "greeting", "hello there": "greeting",
    "good morning": "greeting", "good afternoon": "greeting", "good evening": "greeting",
    "namaste": "greeting", "namaskar": "greeting", "namaskara": "greeting",
    "नमस्ते": "greeting", "नमस्कार": "greeting", "हेलो": "greeting",
    "ನಮಸ್ಕಾರ": "greeting", "ಹಲೋ": "greeting", "నమస్కారం": "greeting", "హలో": "greeting",
    # Thanks
    "thanks": "thanks", "thank you": "thanks", "thank you very much": "thanks",
    "thanks a lot": "thanks", "ok thanks": "thanks", "okay thanks": "thanks",
    "dhanyavaad": "thanks", "dhanyawad": "thanks", "shukriya": "thanks",
    "dhanyavadagalu": "thanks", "dhanyavaadagalu": "thanks",
    "धन्यवाद": "thanks", "शुक्रिया": "thanks",
    "ಧನ್ಯವಾದಗಳು": "thanks", "ಧನ್ಯವಾದ": "thanks", "ವಂದನೆಗಳು": "thanks",
    # Bye
    "bye": "bye", "goodbye": "bye", "see you": "bye", "good night": "bye",
    "alvida": "bye", "अलविदा": "bye", "ಹೋಗಿ ಬರುತ್ತೇನೆ": "bye",
}


_SOCIAL_GREETING_RE = re.compile(
    r"^(?:hi|hello|hey|namaste|namaskar|namaskara)(?:\s+(?:there|good\s+(?:morning|afternoon|evening)))?$",
    re.I,
)


def _classify_social(text: str) -> str | None:
    cleaned = re.sub(r"[,.;:!?।॥]+", " ", (text or "").lower())
    cleaned = " ".join(cleaned.split())
    if not cleaned:
        return None
    exact = _SOCIAL_EXACT_MAP.get(cleaned)
    if exact:
        return exact
    if _SOCIAL_GREETING_RE.match(cleaned):
        return "greeting"
    return None


def _is_simple_social_message(text: str) -> bool:
    """Only match exact, unambiguous social messages."""
    return _classify_social(text) is not None


_PERSONAL_RECALL_RE = re.compile(
    r"\b("
    r"what(?:'s|\s+is)\s+my\s+name|do\s+you\s+(?:know|remember)\s+my|"
    r"remember\s+(?:me|my|what\s+i)|what\s+did\s+i\s+(?:say|tell|mention)|"
    r"what\s+did\s+we\s+(?:talk|discuss)|my\s+(?:allergies|allergy|preference|language)"
    r")\b",
    re.I,
)

_FAST_APPOINTMENT_PATTERNS = (
    re.compile(r"\b(book|schedule|make)\b.*\b(appointment|slot|appoint\w*)\b", re.I),
    re.compile(r"\b(book|schedule)\b.*\b(with\s+)?(dr\.?|doct\w*)\b", re.I),
    re.compile(r"\b(book|schedule)\b", re.I),
    re.compile(r"\b(appointment|slot|booking)\b.*\b(book|schedule|karna|karwana|chahiye|lena|fix)\b", re.I),
    # Reschedule & cancel card popup flows
    re.compile(r"\b(reschedule|postpone)\b", re.I),
    re.compile(r"\b(cancel|move|change)\b.*\b(appointment|booking)\b", re.I),
    re.compile(r"\b(appointment|booking)\b.*\b(cancel|reschedule|postpone|badalna|radd)\b", re.I),
    re.compile(r"^\s*(cancel|reschedule|book)\s*$", re.I),
    # Informal specialty & direct specialty queries ("cardiology", "skin doctor", "orthopedics")
    re.compile(
        r"\b(need|want|see|find|looking\s+for)\s+(?:a|an)\s+"
        r"(skin|heart|bone|child|kids|brain|eye|general|family|cardiolog\w*|dermatolog\w*|neurolog\w*|orthop\w*|pediatr\w*)\s*(?:doctor|specialist)?\b",
        re.I,
    ),
    re.compile(r"(अपॉइंटमेंट.*(बुक|चाहिए|लेना|करना|कराना|रद्द|कैंसल|रीशेड्यूल)|बुक.*अपॉइंटमेंट|रीशेड्यूल)"),
    re.compile(r"(ಅಪಾಯಿಂಟ್.*(ಬುಕ್|ಬೇಕು|ಬೇಕಾಗಿದೆ|ಮಾಡಿ|ರದ್ದು|ಕ್ಯಾನ್ಸಲ್|ಬದಲಾಯಿಸಿ)|ಬುಕ್.*ಅಪಾಯಿಂಟ್)"),
)

_STANDALONE_SPECIALTY_RE = re.compile(
    r"\b(cardiology|cardiologist|dermatology|dermatologist|orthopedics|orthopaedic|orthopedic|"
    r"pediatrics|pediatrician|neurology|neurologist|general\s+physician|general\s+medicine|"
    r"bone\s+doctor|skin\s+doctor|heart\s+doctor|brain\s+doctor|child\s+doctor|"
    r"bone|fracture|broken\s+(?:arm|leg|bone|wrist|ankle)|knee\s+pain|joint\s+pain|spine\s+pain|back\s+pain|"
    r"migraine|skin\s+rash|acne|eczema|hair\s+fall)\b",
    re.I,
)

_FAST_CRUD_PATTERNS = (
    re.compile(
        r"\b(availab\w*|slots?|timings?|schedule)\b.*\b"
        r"(doct\w*|dr\.?|cardiologists?|dermatologists?|neurologists?|orthopedics?|pediatricians?|physicians?)\b",
        re.I,
    ),
    re.compile(
        r"\b(doct\w*|dr\.?|cardiologists?|dermatologists?|neurologists?|orthopedics?|pediatricians?|physicians?)\b"
        r".*\b(availab\w*|slots?|timings?|schedule)\b",
        re.I,
    ),
    re.compile(r"\b(my appointments?|check my appointment|appointment status|my profile)\b", re.I),
    re.compile(r"\b(what|which|show|list|view|check|do i have)\b.*\b(appointments?|bookings?)\b", re.I),
    re.compile(
        r"\b(which|what|who|tell|give|list|show|find|check|any)\b.*\b"
        r"(doct\w*|dr\.?|specialists?|cardiologists?|dermatologists?|neurologists?|orthopedics?|pediatricians?|physicians?)\b",
        re.I,
    ),
    # Hindi & Kannada doctor availability keywords
    re.compile(r"(डॉक्टर.*उपलब्ध|उपलब्ध.*डॉक्टर|स्लॉट)"),
    re.compile(r"(ಡಾಕ್ಟರ್.*ಲಭ್ಯ|ವೈದ್ಯರು.*ಲಭ್ಯ|ಸ್ಲಾಟ್)"),
)

_FAST_RAG_PATTERNS = (
    re.compile(
        r"\b(visiting hours|opd timings?|emergency department|pharmacy|consultation fees?|"
        r"parking|canteen|icu|hospital address|location)\b",
        re.I,
    ),
    re.compile(r"(अस्पताल|समय|इमरजेंसी|दवाखाना|फ़ीस|फीस|पता)"),
    re.compile(r"(ಆಸ್ಪತ್ರೆ|ಸಮಯ|ತುರ್ತು|ಫಾರ್ಮಸಿ|ಶುಲ್ಕ|ವಿಳಾಸ)"),
)


def _fast_route(text: str) -> str | None:
    """Deterministic fast-path router across conversational, appointment, crud, and rag."""
    if _is_simple_social_message(text) or _PERSONAL_RECALL_RE.search(text or ""):
        return "conversational"
    for pat in _FAST_CRUD_PATTERNS:
        if pat.search(text):
            return "crud"
    for pat in _FAST_APPOINTMENT_PATTERNS:
        if pat.search(text):
            return "appointment"
    for pat in _FAST_RAG_PATTERNS:
        if pat.search(text):
            return "rag"
    # Standalone specialty ask ("cardiology", "about cardiology") -> Doctor Card popup
    if _STANDALONE_SPECIALTY_RE.search(text or ""):
        return "appointment"
    return None


async def decide_route(state: TurnState) -> dict:
    """Deterministic router without an extra intent-classifier LLM hop."""

    t_intent0 = time.perf_counter()
    transcript = state.get("transcript") or ""
    conversation_id = str(state.get("conversation_id") or "")

    # Zero-latency (<2ms) emergency & human-handoff guard before Redis/Qdrant/Groq.
    is_emergency, esc_priority, esc_reason = detect_emergency_or_handoff(transcript)
    if is_emergency:
        add_metric("intent_classification_ms", (time.perf_counter() - t_intent0) * 1000.0)
        return {
            "route": "escalation",
            "escalation_priority": esc_priority,
            "escalation_reason": esc_reason,
            "clarification_question": "",
            "resume_booking_line": "",
            "ui_events": [],
        }

    # Check existing workflow state first - run appointment, pending, and
    # booking_state reads concurrently since they are independent.
    t_redis0 = time.perf_counter()
    appointment_task = asyncio.create_task(get_appointment_state(conversation_id))
    pending_task = asyncio.create_task(get_pending_action(conversation_id)) if conversation_id else None
    booking_task = asyncio.create_task(get_booking_state(conversation_id)) if conversation_id else None

    appointment_result = await appointment_task
    pending_result = await pending_task if pending_task is not None else None
    booking_result = await booking_task if booking_task is not None else None
    add_metric("redis_ms", (time.perf_counter() - t_redis0) * 1000.0)

    if state.get("selection"):
        add_metric("intent_classification_ms", (time.perf_counter() - t_intent0) * 1000.0)
        return {"route": "appointment", "clarification_question": "", "resume_booking_line": "", "ui_events": []}

    existing_appointment = appointment_result
    appointment_active = (
        existing_appointment is not None
        and existing_appointment.stage in APPOINTMENT_ACTIVE_STAGES
    )

    if booking_result is not None:
        if is_mid_booking_info_question(transcript) and not _DOCTOR_INFO_RE.search(transcript):
            lang = state.get("language") or DEFAULT_LANGUAGE
            ev = rebuild_suggestions_event(booking_result)
            add_metric("intent_classification_ms", (time.perf_counter() - t_intent0) * 1000.0)
            return {
                "route": "rag",
                "clarification_question": "",
                "resume_booking_line": format_resume_line(booking_result, lang),
                "ui_events": [ev] if ev else [],
            }
        add_metric("intent_classification_ms", (time.perf_counter() - t_intent0) * 1000.0)
        return {"route": "appointment", "clarification_question": "", "resume_booking_line": "", "ui_events": []}

    # Existing appointment/CRUD workflows take priority.
    if pending_result or appointment_active:
        add_metric("intent_classification_ms", (time.perf_counter() - t_intent0) * 1000.0)
        return {
            "route": "crud",
            "clarification_question": "",
            "resume_booking_line": "",
            "ui_events": [],
        }

    # Deterministic fast path for unambiguous social, CRUD, and FAQ turns.
    fast = _fast_route(transcript)
    route = fast if fast is not None else "rag"
    add_metric("intent_classification_ms", (time.perf_counter() - t_intent0) * 1000.0)
    return {
        "route": route,
        "clarification_question": "",
    }



async def escalation_node(state: TurnState) -> dict:
    """Handle clinical emergencies & human-handoff requests with 0 LLM calls."""
    transcript = state.get("transcript") or ""
    conversation_id = str(state.get("conversation_id") or "")
    user_id = str(state.get("user_id") or "")
    lang = state.get("language") or DEFAULT_LANGUAGE
    priority = state.get("escalation_priority") or "critical"
    reason = state.get("escalation_reason") or "emergency_or_handoff"

    contacts = await asyncio.to_thread(get_emergency_contacts, False)
    spoken_text, ui_message = build_escalation_speech(priority, contacts)

    await asyncio.to_thread(
        log_escalation,
        conversation_id=conversation_id,
        user_id=user_id,
        reason=reason,
        priority=priority,
        ai_summary=f"Caller said: {transcript[:200]}",
    )

    ui_event = {
        "type": "emergency_escalation",
        "priority": priority,
        "message": ui_message,
        "contacts": [
            {
                "label": c["label"],
                "department": c["department"],
                "phone": c["phone"],
            }
            for c in contacts
        ],
    }

    updated = _append_exchange(state.get("messages"), transcript, spoken_text)
    return {
        "route": "escalation",
        "response": spoken_text,
        "reply_language": lang,
        "messages": updated,
        "ui_events": [ui_event],
    }


async def conversational_node(state: TurnState) -> dict:
    """Handle greetings/thanks/bye with pre-synthesized replies (0 LLM calls), or general chat."""
    transcript = state.get("transcript") or ""
    clarification = state.get("clarification_question")
    lang = state.get("language") or DEFAULT_LANGUAGE

    social_kind = _classify_social(transcript)
    if clarification:
        answer = clarification
    elif social_kind in SOCIAL_REPLIES:
        lang_key = lang if lang in ("en-IN", "hi-IN", "kn-IN") else "en-IN"
        choices = SOCIAL_REPLIES[social_kind].get(lang_key) or SOCIAL_REPLIES[social_kind]["en-IN"]
        answer = random.choice(choices)
    else:
        # build_context only runs on the rag path; assemble the memory
        # block here so long-term facts/summary reach this LLM too.
        memory_context = state.get("memory_context") or ""
        if not memory_context and MEMORY_ENABLED:
            memory_context = build_context(
                summary=state.get("summary") or "",
                facts=state.get("facts") or [],
                semantic_snippets=state.get("semantic_snippets") or [],
                messages=state.get("messages") or [],
                rag_context="",
                budget_tokens=MEMORY_CONTEXT_TOKEN_BUDGET,
            )["memory_context"]

        # Standard polite conversational generation (uses streaming so graph.astream emits tokens)
        parts: list[str] = []
        async for tok in stream_response(
            transcript=transcript,
            business_id=None,
            history=state.get("messages") or None,
            memory_context=memory_context or None,
        ):
            parts.append(tok)
        answer = "".join(parts)

    return {
        "response": answer,
        "reply_language": state.get("language") or DEFAULT_LANGUAGE,
        "messages": _append_exchange(
            state.get("messages"), transcript, answer
        ),
    }


async def appointment_node(state: TurnState) -> dict:
    """Step-by-step booking & confirmation flow with deterministic UI suggestions."""
    transcript = state.get("transcript") or ""
    conversation_id = str(state.get("conversation_id") or "")
    language = state.get("language") or DEFAULT_LANGUAGE

    sugg_res = await handle_booking_suggestion_turn(
        transcript=transcript,
        conversation_id=conversation_id,
        user_id=state.get("user_id"),
        user_name=state.get("user_name") or "",
        user_email=state.get("user_email") or "",
        user_role=state.get("user_role") or "patient",
        language=language,
        selection=state.get("selection"),
    )
    if sugg_res is not None and not sugg_res.get("mid_booking_rag"):
        answer = str(sugg_res.get("response") or "")
        ui_events = list(sugg_res.get("events") or [])
        return {
            "response": answer,
            "reply_language": language,
            "ui_events": ui_events,
            "rag_context": "",
            "memory_context": "",
            "history": [],
            "semantic_snippets": [],
            "messages": _append_exchange(
                state.get("messages"), transcript, answer
            ),
        }

    # Graceful fallback to MongoDB CRUD tools if suggestion flow did not match
    return await crud_node(state)


async def crud_node(state: TurnState) -> dict:
    """Run deterministic booking suggestions first, then availability, then LLM CRUD tools."""
    transcript = state.get("transcript") or ""
    conversation_id = str(state.get("conversation_id") or "")
    language = state.get("language") or DEFAULT_LANGUAGE
    ui_events: list[dict] = []

    sugg_res = await handle_booking_suggestion_turn(
        transcript=transcript,
        conversation_id=conversation_id,
        user_id=state.get("user_id"),
        user_name=state.get("user_name") or "",
        user_email=state.get("user_email") or "",
        user_role=state.get("user_role") or "patient",
        language=language,
        selection=state.get("selection"),
    )
    if sugg_res is not None and not sugg_res.get("mid_booking_rag"):
        answer = str(sugg_res.get("response") or "")
        ui_events = list(sugg_res.get("events") or [])
        return {
            "response": answer,
            "reply_language": language,
            "ui_events": ui_events,
            "rag_context": "",
            "memory_context": "",
            "history": [],
            "semantic_snippets": [],
            "messages": _append_exchange(
                state.get("messages"), transcript, answer
            ),
        }

    pending = await get_pending_action(conversation_id) if conversation_id else None
    answer = None
    if not pending:
        answer = await asyncio.to_thread(try_deterministic_availability, transcript, language)

    if answer is None:
        intent_hint = None if pending else detect_crud_sub_intent(transcript)
        answer = await run_crud_agent_turn(
            transcript=transcript,
            user_id=state.get("user_id"),
            user_name=state.get("user_name") or "",
            user_email=state.get("user_email") or "",
            user_role=state.get("user_role") or "patient",
            conversation_id=conversation_id,
            history=state.get("messages") or [],
            facts=state.get("facts") or [],
            intent_hint=intent_hint,
            language=language,
            language_name=state.get("language_name") or "",
        )

    return {
        "response": answer,
        "reply_language": language,
        "ui_events": ui_events,
        "rag_context": "",
        "memory_context": "",
        "history": [],
        "semantic_snippets": [],
        "messages": _append_exchange(
            state.get("messages"), transcript, answer
        ),
    }


async def retrieve_rag(state: TurnState) -> dict:
    """Fetch business context from the vector store (existing RAG).

    Hard-capped and failure-tolerant: if embeddings or Qdrant are slow
    or unreachable the turn continues with an empty RAG context.
    """
    transcript = state.get("transcript") or ""

    rag_timeout = (RAG_EMBEDDING_TIMEOUT_MS + QDRANT_SEARCH_TIMEOUT_MS + 100) / 1000.0
    try:
        rag_context = await asyncio.wait_for(
            retrieve_business_context(
                question=transcript,
                business_id=RAG_DEFAULT_BUSINESS_ID,
            ),
            timeout=rag_timeout,
        )
    except Exception as error:
        logger.warning("RAG retrieval failed: %r", error)
        rag_context = ""

    return {"rag_context": rag_context}


async def build_context_node(state: TurnState) -> dict:
    """Assemble history + memory within the token budget."""
    if not MEMORY_ENABLED:
        return {"memory_context": "", "history": []}

    result = build_context(
        summary=state.get("summary") or "",
        facts=state.get("facts") or [],
        semantic_snippets=state.get("semantic_snippets") or [],
        messages=state.get("messages") or [],
        rag_context=state.get("rag_context") or "",
        budget_tokens=MEMORY_CONTEXT_TOKEN_BUDGET,
    )

    return {
        "memory_context": result["memory_context"],
        "history": result["history"],
    }


async def generate_node(state: TurnState) -> dict:
    """Call the LLM with history + memory + RAG context."""
    transcript = state.get("transcript") or ""

    # Same guard as before: RAG business must be configured.
    if not RAG_DEFAULT_BUSINESS_ID:
        answer = "The receptionist is not fully configured yet."
        return {
            "response": answer,
            "reply_language": DEFAULT_LANGUAGE,
            "messages": _append_exchange(
                state.get("messages"), transcript, answer
            ),
        }

    # Language instruction for non-English callers (the original
    # answer_question behaviour), applied only to this LLM call.
    language = state.get("language") or DEFAULT_LANGUAGE
    language_name = state.get("language_name") or ""

    if language != DEFAULT_LANGUAGE and language_name:
        prompted = (
            f"{transcript}\n\n"
            f"(Reply in {language_name}, in short spoken sentences, "
            f"without markdown or lists.)"
        )
    else:
        prompted = transcript

    memory_context = state.get("memory_context") or ""
    history = state.get("history") or []
    rag_ctx = state.get("rag_context") or ""

    # Always include authoritative MongoDB Hospital Info so location, timings,
    # visiting hours, fees, insurance, and emergency contacts never hallucinate.
    try:
        from services.hospital_info import format_hospital_info_for_llm

        db_hospital_ctx = await asyncio.to_thread(
            format_hospital_info_for_llm,
            RAG_DEFAULT_BUSINESS_ID,
        )
        if db_hospital_ctx:
            rag_ctx = f"{db_hospital_ctx}\n\n{rag_ctx}".strip() if rag_ctx else db_hospital_ctx
    except Exception:
        pass

    # TTL FAQ answer cache (0 LLM calls on repeat FAQ questions, works past daily cap).
    is_faq_eligible = (_fast_route(transcript) == "rag") and not history
    if is_faq_eligible:
        cached_faq = get_cached_faq_answer(transcript, RAG_DEFAULT_BUSINESS_ID, language)
        if cached_faq:
            return {
                "response": cached_faq,
                "reply_language": language,
                "rag_context": "",
                "memory_context": "",
                "history": [],
                "semantic_snippets": [],
                "messages": _append_exchange(
                    state.get("messages"), transcript, cached_faq
                ),
            }

    parts: list[str] = []
    async for tok in stream_response(
        prompted,
        business_id=RAG_DEFAULT_BUSINESS_ID,
        history=history or None,
        memory_context=memory_context or None,
        retrieved_context=rag_ctx,
    ):
        parts.append(tok)
    answer = "".join(parts)
    if is_faq_eligible and answer:
        set_cached_faq_answer(transcript, RAG_DEFAULT_BUSINESS_ID, answer, language)

    # Fire-and-forget Knowledge Gap tracking when the AI couldn't answer a hospital question
    if answer and transcript:
        try:
            from services.knowledge_gaps import schedule_knowledge_gap_check

            schedule_knowledge_gap_check(
                question=transcript,
                answer=answer,
                language=language,
                user_id=state.get("user_id"),
                conversation_id=state.get("conversation_id"),
            )
        except Exception:
            pass

    resume_line = state.get("resume_booking_line") or ""
    if resume_line and answer:
        answer = f"{answer.rstrip()} {resume_line}"

    return {
        "response": answer,
        "reply_language": language,
        "ui_events": state.get("ui_events") or [],
        "rag_context": "",
        "memory_context": "",
        "history": [],
        "semantic_snippets": [],
        "messages": _append_exchange(
            state.get("messages"), transcript, answer
        ),
    }


# ------------------------------------------------------------------
# Popup Decision Node (decides whether to render a UI card popup)
# ------------------------------------------------------------------

_DOCTOR_QUERY_RE = re.compile(
    r"\b(doct\w*|dr\.?|specialists?|cardiolog\w*|dermatolog\w*|neurolog\w*|"
    r"orthop\w*|pediatr\w*|physicians?)\b|(डॉक्टर|ಡಾಕ್ಟರ್|ವೈದ್ಯರು)",
    re.I,
)
_ALL_DOCTORS_RE = re.compile(
    r"\b(all\s+doct\w*|list\s+(?:of\s+)?doct\w*|show\s+doct\w*|doct\w*\s+names?|"
    r"who\s+are\s+(?:the\s+)?doct\w*|which\s+doct\w*\s+do\s+you\s+have|"
    r"available\s+doct\w*|our\s+doct\w*|tell\s+(?:all\s+)?doct\w*)\b",
    re.I,
)


def _fetch_full_doctors_sync() -> list[dict[str, Any]]:
    from database.mongodb import get_db

    db = get_db()
    if db is None:
        return []
    rows = list(
        db["doctors"].find(
            {"available": True},
            {
                "_id": 1,
                "doctor_id": 1,
                "name": 1,
                "department": 1,
                "specialization": 1,
                "qualification": 1,
                "experience": 1,
                "consultation_fee": 1,
                "location": 1,
                "languages": 1,
                "bio": 1,
            },
        )
    )
    out: list[dict[str, Any]] = []
    for d in rows:
        name = str(d.get("name") or "").strip()
        if not name:
            continue
        spec = str(d.get("specialization") or "").strip()
        dept = str(d.get("department") or spec or "General").strip()
        out.append({
            "doctor_id": str(d.get("doctor_id") or d["_id"]),
            "name": name,
            "department": dept,
            "specialization": spec or dept,
            "qualification": str(d.get("qualification") or "").strip(),
            "experience": d.get("experience"),
            "consultation_fee": d.get("consultation_fee"),
            "location": str(d.get("location") or "").strip(),
            "languages": list(d.get("languages") or []),
            "bio": str(d.get("bio") or "").strip(),
        })
    return out


async def popup_decision_node(state: TurnState) -> dict:
    """Decide whether this turn should display an interactive UI popup card.

    - Preserves existing popups (booking/reschedule/cancel wizard, emergency card).
    - For doctor directory / specific doctor queries without an active wizard,
      emits a `doctor_directory_popup` (`scope="all"` or `scope="single"`).
    - For greetings / general FAQs / non-visual replies, sets `use_popup=False`.
    """
    existing_events = state.get("ui_events") or []
    if any(
        isinstance(ev, dict)
        and ev.get("type") in (
            "booking_suggestions",
            "booking_suggestions_clear",
            "emergency_escalation",
            "booking_confirmed",
        )
        for ev in existing_events
    ):
        return {"use_popup": True}

    route = str(state.get("route") or "")
    if route in ("escalation", "conversational"):
        return {"use_popup": False}

    transcript = (state.get("transcript") or "").strip()
    if not transcript or not _DOCTOR_QUERY_RE.search(transcript):
        return {"use_popup": False}

    doctors = await asyncio.to_thread(_fetch_full_doctors_sync)
    if not doctors:
        return {"use_popup": False}

    lower = transcript.lower()

    # 1. Check if caller asked about one specific doctor by name
    named_matches: list[dict[str, Any]] = []
    for d in doctors:
        d_low = d["name"].lower()
        no_dr = d_low.replace("dr.", "").strip()
        if d_low in lower or (no_dr and no_dr in lower):
            named_matches.append(d)

    if len(named_matches) == 1:
        doc = named_matches[0]
        return {
            "use_popup": True,
            "ui_events": [
                {
                    "type": "doctor_directory_popup",
                    "scope": "single",
                    "title": f"{doc['name']} — {doc['specialization']}",
                    "doctors": [doc],
                }
            ],
        }

    # 2. Check if caller asked for a specific department/specialty (not "all doctors")
    if not _ALL_DOCTORS_RE.search(transcript):
        from services.booking_suggestions import _SPEC_KEYWORDS

        matched_specs = [
            spec
            for spec, kws in _SPEC_KEYWORDS.items()
            if any(kw in lower for kw in kws)
        ]
        spec_matches = [
            d
            for d in doctors
            if any(
                ms.lower() in d["specialization"].lower()
                or ms.lower() in d["department"].lower()
                for ms in matched_specs
            )
        ]
        if spec_matches:
            scope = "single" if len(spec_matches) == 1 else "department"
            title = (
                f"{spec_matches[0]['name']} — {spec_matches[0]['specialization']}"
                if scope == "single"
                else f"{matched_specs[0]} Specialists"
            )
            return {
                "use_popup": True,
                "ui_events": [
                    {
                        "type": "doctor_directory_popup",
                        "scope": scope,
                        "title": title,
                        "doctors": spec_matches,
                    }
                ],
            }

    # 3. General / "all doctors" query -> popup complete list with departments
    return {
        "use_popup": True,
        "ui_events": [
            {
                "type": "doctor_directory_popup",
                "scope": "all",
                "title": "Our Doctors & Departments",
                "doctors": doctors,
            }
        ],
    }


# ------------------------------------------------------------------
# Graph
# ------------------------------------------------------------------

_checkpointer = None
_checkpointer_initialized = False
_graph = None


def _get_checkpointer():
    """MongoDB checkpointer wrapped with DeferredMongoCheckpointer."""
    global _checkpointer, _checkpointer_initialized

    if _checkpointer_initialized:
        return _checkpointer

    _checkpointer_initialized = True

    try:
        from langgraph.checkpoint.mongodb import MongoDBSaver

        from config import MONGO_DB_NAME
        from database.mongodb import get_mongo_client
        from services.checkpoint_saver import DeferredMongoCheckpointer

        client = get_mongo_client()
        if client is None:
            raise RuntimeError("MongoDB client unavailable")

        inner = MongoDBSaver(client, db_name=MONGO_DB_NAME)
        _checkpointer = DeferredMongoCheckpointer(inner)
        print(
            "LangGraph MongoDB checkpointer ready (deferred background flush, "
            f"db={MONGO_DB_NAME})."
        )

    except Exception as error:
        _checkpointer = None
        print(
            "LangGraph checkpointer unavailable, continuing "
            f"without persisted graph state: {error!r}"
        )

    return _checkpointer


async def flush_conversation_checkpoint(conversation_id: str) -> None:
    """Flush any pending checkpoint write for ``conversation_id``."""
    cp = _checkpointer
    if cp is not None and hasattr(cp, "flush_thread"):
        await cp.flush_thread(str(conversation_id))


async def flush_all_checkpoints() -> None:
    """Flush all pending checkpoint writes on shutdown."""
    cp = _checkpointer
    if cp is not None and hasattr(cp, "flush_all"):
        await cp.flush_all()


def _wrap_checkpointer_metrics(cp: Any) -> None:
    """Wrap checkpointer load/save methods to record checkpoint_load_ms / checkpoint_save_ms."""
    for method_name, metric_name in (
        ("get_tuple", "checkpoint_load_ms"),
        ("put", "checkpoint_save_ms"),
        ("put_writes", "checkpoint_save_ms"),
    ):
        orig = getattr(cp, method_name, None)
        if orig is None:
            continue

        def _make_sync(fn, m_name):
            def _wrapped(*args, **kwargs):
                t0 = time.perf_counter()
                try:
                    return fn(*args, **kwargs)
                finally:
                    add_metric(m_name, (time.perf_counter() - t0) * 1000.0)
            return _wrapped

        setattr(cp, method_name, _make_sync(orig, metric_name))

    for method_name, metric_name in (
        ("aget_tuple", "checkpoint_load_ms"),
        ("aput", "checkpoint_save_ms"),
        ("aput_writes", "checkpoint_save_ms"),
    ):
        orig = getattr(cp, method_name, None)
        if orig is None:
            continue

        def _make_async(fn, m_name):
            async def _wrapped(*args, **kwargs):
                t0 = time.perf_counter()
                try:
                    return await fn(*args, **kwargs)
                finally:
                    add_metric(m_name, (time.perf_counter() - t0) * 1000.0)
            return _wrapped

        setattr(cp, method_name, _make_async(orig, metric_name))


def _get_graph():
    """Compile the turn graph once (lazily)."""
    global _graph

    if _graph is not None:
        return _graph

    builder = StateGraph(TurnState)

    builder.add_node("load_memory", load_memory)
    builder.add_node("decide_route", decide_route)
    builder.add_node("escalation_node", escalation_node)
    builder.add_node("appointment_node", appointment_node)
    builder.add_node("crud_node", crud_node)
    builder.add_node("conversational_node", conversational_node)
    builder.add_node("retrieve_rag", retrieve_rag)
    builder.add_node("build_context", build_context_node)
    builder.add_node("generate_node", generate_node)
    builder.add_node("popup_decision_node", popup_decision_node)

    builder.add_edge(START, "load_memory")
    builder.add_edge("load_memory", "decide_route")

    builder.add_conditional_edges(
        "decide_route",
        lambda state: state.get("route") or "rag",
        {
            "escalation": "escalation_node",
            "appointment": "appointment_node",
            "crud": "crud_node",
            "conversational": "conversational_node",
            "rag": "retrieve_rag",
        },
    )

    builder.add_edge("retrieve_rag", "build_context")
    builder.add_edge("build_context", "generate_node")
    builder.add_edge("escalation_node", "popup_decision_node")
    builder.add_edge("appointment_node", "popup_decision_node")
    builder.add_edge("crud_node", "popup_decision_node")
    builder.add_edge("conversational_node", "popup_decision_node")
    builder.add_edge("generate_node", "popup_decision_node")
    builder.add_edge("popup_decision_node", END)

    _graph = builder.compile(checkpointer=_get_checkpointer())
    return _graph


# ------------------------------------------------------------------
# Public entry point
# ------------------------------------------------------------------

_STREAMABLE_ANSWER_NODES = frozenset({"conversational_node", "generate_node"})


async def run_turn_stream(
    *,
    user_id: Any,
    conversation_id: str,
    language: str,
    transcript: str,
    language_name: str = "",
    user_name: str = "",
    user_email: str = "",
    user_role: str = "patient",
    selection: Optional[dict[str, str]] = None,
):
    """Stream one turn through LangGraph using ``stream_mode=['messages', 'updates']``.

    Yields:
      - ``{"type": "token", "delta": str}`` for final-answer content tokens only
        (router/tool/reasoning tokens are excluded).
      - ``{"type": "final", "response": str, "reply_language": str, "route": str}``
        once the answer node completes.
    """
    own_token = None
    metrics = get_turn_metrics()
    if metrics is None:
        metrics, own_token = start_turn_metrics(conversation_id=str(conversation_id))

    try:
        # Start shared query embedding concurrently as soon as transcript arrives
        # (only when the turn may need RAG or semantic memory).
        clean_t = (transcript or "").strip()
        if (
            clean_t
            and metrics.shared_embed_task is None
            and not detect_emergency_or_handoff(clean_t)[0]
            and not _is_simple_social_message(clean_t)
            and _fast_route(clean_t) not in ("crud", "appointment")
        ):
            from services.embeddings import embed_query_cached
            metrics.shared_embed_task = asyncio.create_task(
                asyncio.to_thread(embed_query_cached, clean_t)
            )

        graph = _get_graph()

        initial: TurnState = {
            "user_id": str(user_id),
            "user_role": str(user_role or "patient"),
            "conversation_id": str(conversation_id),
            "language": language or DEFAULT_LANGUAGE,
            "language_name": language_name or "",
            "transcript": transcript,
            "user_name": user_name or "",
            "user_email": user_email or "",
            "selection": selection,
            "resume_booking_line": "",
            "ui_events": [],
            "escalation_priority": "",
            "escalation_reason": "",
        }

        route = ""
        final_response = ""
        reply_language = language or DEFAULT_LANGUAGE
        streamed_any = False

        t_graph0 = time.perf_counter()
        async for mode, payload in graph.astream(
            initial,
            config={"configurable": {"thread_id": str(conversation_id)}},
            stream_mode=["messages", "updates"],
        ):
            if mode == "messages":
                msg_chunk, metadata = payload
                node_name = (metadata or {}).get("langgraph_node", "")
                if node_name not in _STREAMABLE_ANSWER_NODES:
                    continue
                content = getattr(msg_chunk, "content", None)
                if isinstance(content, str) and content:
                    streamed_any = True
                    yield {"type": "token", "delta": content}
            elif mode == "updates" and isinstance(payload, dict):
                for node_name, node_out in payload.items():
                    if not isinstance(node_out, dict):
                        continue
                    if "route" in node_out and node_out["route"]:
                        route = str(node_out["route"])
                    if "ui_events" in node_out and node_out["ui_events"]:
                        for uev in node_out["ui_events"]:
                            if uev:
                                yield {"type": "ui_event", "event": uev}
                    if "response" in node_out and node_out["response"] is not None:
                        final_response = str(node_out["response"])
                        reply_language = str(node_out.get("reply_language") or reply_language)
                        if not streamed_any and final_response:
                            # Non-streamed nodes (crud_node, appointment_node, canned clarification)
                            yield {"type": "token", "delta": final_response}

        graph_total_ms = (time.perf_counter() - t_graph0) * 1000.0
        metrics.whole_graph_ms = graph_total_ms
        accounted = (
            metrics.checkpoint_load_ms
            + metrics.checkpoint_save_ms
            + metrics.intent_classification_ms
            + metrics.intent_llm_ms
            + metrics.memory_search_ms
            + metrics.rag_embedding_ms
            + metrics.rag_qdrant_search_ms
            + metrics.llm_generation_ms
            + metrics.tool_exec_ms
        )
        metrics.graph_transition_ms = max(0.0, graph_total_ms - accounted)

        metrics.route = route
        cp = _checkpointer
        if cp is not None and hasattr(cp, "schedule_flush"):
            cp.schedule_flush(str(conversation_id), metrics_ref=metrics)
        yield {
            "type": "final",
            "response": final_response,
            "reply_language": reply_language,
            "route": route,
        }
    finally:
        if own_token is not None:
            metrics.total_ms = (time.perf_counter() - metrics.turn_started) * 1000.0
            metrics.log_json()
            reset_turn_metrics(own_token)


async def run_turn(
    *,
    user_id: Any,
    conversation_id: str,
    language: str,
    transcript: str,
    language_name: str = "",
    user_name: str = "",
    user_email: str = "",
    user_role: str = "patient",
    selection: Optional[dict[str, str]] = None,
) -> dict:
    """Run one full turn through the LangGraph orchestrator.

    Returns the final graph state; ``response`` and ``reply_language``
    are what the voice layer needs to send + speak. Raises on failure
    so the existing turn_worker fallback path is used.
    """
    own_token = None
    metrics = get_turn_metrics()
    if metrics is None:
        metrics, own_token = start_turn_metrics(conversation_id=str(conversation_id))

    try:
        # Start shared query embedding concurrently as soon as transcript arrives
        # (only when the turn may need RAG or semantic memory).
        clean_t = (transcript or "").strip()
        if (
            clean_t
            and metrics.shared_embed_task is None
            and not detect_emergency_or_handoff(clean_t)[0]
            and not _is_simple_social_message(clean_t)
            and _fast_route(clean_t) not in ("crud", "appointment")
        ):
            from services.embeddings import embed_query_cached
            metrics.shared_embed_task = asyncio.create_task(
                asyncio.to_thread(embed_query_cached, clean_t)
            )

        graph = _get_graph()

        initial: TurnState = {
            "user_id": str(user_id),
            "user_role": str(user_role or "patient"),
            "conversation_id": str(conversation_id),
            "language": language or DEFAULT_LANGUAGE,
            "language_name": language_name or "",
            "transcript": transcript,
            "user_name": user_name or "",
            "user_email": user_email or "",
            "selection": selection,
            "resume_booking_line": "",
            "ui_events": [],
            "escalation_priority": "",
            "escalation_reason": "",
        }

        final_state = await graph.ainvoke(
            initial,
            config={
                "configurable": {
                    "thread_id": str(conversation_id),
                }
            },
        )
        if final_state:
            metrics.route = str(final_state.get("route") or "")

        return final_state or {}
    finally:
        if own_token is not None:
            metrics.total_ms = (time.perf_counter() - metrics.turn_started) * 1000.0
            metrics.log_json()
            reset_turn_metrics(own_token)

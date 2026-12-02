"""Intelligent multilingual intent understanding and entity analysis using Groq LLM.

Translates and understands conversational queries in English, Hindi, Kannada, Telugu,
handles typos, incomplete sentences, extracts entities (doctors, departments, dates, times,
patient details), resolves follow-ups using conversation history, and classifies the optimal route:
- 'crud': Doctor searches, availability checks, appointment operations (book/reschedule/cancel/status),
          patient profile views/updates.
- 'rag': Hospital knowledge, departments, facilities, policies, visiting hours, contact details, FAQs.
- 'conversational': Greetings, thanks, polite banter, confirmations, or clarification requests.
"""
from __future__ import annotations

import time
import json
import logging
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq

from config import (
    GROQ_API_KEY,
    GROQ_MAX_RETRIES,
    GROQ_MODEL,
    GROQ_REASONING_EFFORT,
    GROQ_VOICE_TIMEOUT_SECONDS,
)
from services.perf_metrics import invoke_groq_with_429_guard, make_groq_async_client

logger = logging.getLogger(__name__)

INTENT_ANALYSIS_SYSTEM_PROMPT = """You are an intelligent NLP Intent & Entity Router for a hospital voice receptionist.
The hospital operates in India and serves callers speaking English, Hindi, Kannada, Telugu, or mixed languages (Hinglish, Kanglish, etc.).

Your job:
1. Understand the caller's request in ANY phrasing, even with typos, informal tone, regional dialects, or incomplete sentences.
2. Resolve pronouns and contextual references (e.g., "him", "her", "that doctor", "tomorrow at same time", "yes do that") using the provided recent conversation history.
3. Categorize the intent into one of three routes:
   - "crud":
     * Doctor searches, doctor profiles, timings, availability, specializations.
     * Appointments: booking, rescheduling, cancelling, checking appointment status, listing user's appointments.
     * Patient info: viewing or updating the caller's authorized profile/contact details.
   - "rag":
     * Hospital facilities, departments, visiting hours, location, directions, policies, consultation fees, contact details, general hospital FAQs.
   - "conversational":
     * Greetings, thank you, goodbyes, chit-chat, ambiguous single words, or pure clarification without actionable queries.
     * Recalling things the caller themselves shared in conversation (e.g., "What is my name?", "What am I allergic to?", "What did I just ask?"). Do NOT route those to "crud".

4. Extract structured entities:
   - intent: One of [find_doctor, check_availability, book_appointment, reschedule_appointment, cancel_appointment, check_appointment_status, list_appointments, view_patient_profile, update_patient_profile, hospital_faq, greeting, farewell, confirmation, cancellation_intent, general_chat, clarification_needed]
   - doctor_name: Full or partial name if mentioned.
   - department: Medical specialty or department (e.g., Cardiology, Orthopedics, Pediatrics).
   - date: Target date in YYYY-MM-DD format if mentioned or inferable (relative to current date).
   - time: Target time string if mentioned (e.g., '10:30 AM', '14:00').
   - appointment_id: Specific appointment ID if mentioned or tracked.
   - phone: Phone number if provided for patient profile updates.
   - address: Address if provided.
   - needs_clarification: True if the request is ambiguous or critical info is missing to proceed.
   - clarification_question: Helpful, concise natural question to ask the caller if clarification is needed.

Output MUST strictly adhere to the requested schema.
"""


class IntentAnalysisResult(BaseModel):
    route: Literal["crud", "rag", "conversational"] = Field(
        description="Routing destination for the request."
    )
    intent: str = Field(
        default="general_chat",
        description="Specific recognized intent category.",
    )
    doctor_name: Optional[str] = Field(default=None, description="Doctor name if detected.")
    department: Optional[str] = Field(default=None, description="Department or specialty.")
    date: Optional[str] = Field(default=None, description="Target date in YYYY-MM-DD format.")
    time: Optional[str] = Field(default=None, description="Target time string if provided.")
    appointment_id: Optional[str] = Field(default=None, description="Appointment ID if provided.")
    phone: Optional[str] = Field(default=None, description="Phone number if provided.")
    address: Optional[str] = Field(default=None, description="Address if provided.")
    needs_clarification: bool = Field(
        default=False,
        description="True if the request is incomplete or ambiguous.",
    )
    clarification_question: Optional[str] = Field(
        default=None,
        description="Clarification prompt for caller.",
    )


_INTENT_HTTP_CLIENT = None


def _get_intent_llm():
    global _INTENT_HTTP_CLIENT
    if _INTENT_HTTP_CLIENT is None:
        _INTENT_HTTP_CLIENT = make_groq_async_client()
    return ChatGroq(
        model=GROQ_MODEL,
        api_key=GROQ_API_KEY,
        temperature=0.0,
        max_tokens=160,
        reasoning_effort=GROQ_REASONING_EFFORT,
        http_async_client=_INTENT_HTTP_CLIENT,
        request_timeout=GROQ_VOICE_TIMEOUT_SECONDS,
        max_retries=GROQ_MAX_RETRIES,
    ).with_structured_output(IntentAnalysisResult)



async def analyze_user_intent(
    transcript: str,
    *,
    current_date: str,
    history: Optional[list[dict[str, str]]] = None,
    pending_action: Optional[dict[str, Any]] = None,
    facts: Optional[list[str]] = None,
) -> IntentAnalysisResult:
    """Analyze caller utterance and extract intent, entities, and route."""

    started = time.perf_counter()

    # 1. Initialize variables before any possible exception
    cleaned = (transcript or "").strip()

    if not cleaned:
        return IntentAnalysisResult(
            route="conversational",
            intent="general_chat",
            needs_clarification=True,
            clarification_question=(
                "Hello! How may I assist you with hospital services "
                "or appointments today?"
            ),
        )

    # 2. Prepare recent conversation history
    history_lines: list[str] = []

    for msg in (history or [])[-6:]:
        role = msg.get("role", "unknown")
        content = msg.get("content", "")

        if content:
            history_lines.append(f"{role.capitalize()}: {content}")

    # 3. Build context prompt before calling Groq
    context_prompt = (
        f"Today's date in India: {current_date}\n\n"
    )

    # Long-term facts (name, language preference, ...) let the router
    # answer identity questions instead of asking for the name again.
    fact_lines = [f"- {f}" for f in (facts or []) if str(f).strip()]
    if fact_lines:
        context_prompt += (
            "Known facts about this caller (from earlier "
            "conversations):\n" + "\n".join(fact_lines) + "\n\n"
        )

    context_prompt += (
        f"Recent conversation turns:\n"
        f"{chr(10).join(history_lines) if history_lines else 'None (First turn)'}\n\n"
    )

    if pending_action:
        context_prompt += (
            "Active pending confirmation state:\n"
            f"{json.dumps(pending_action, default=str)}\n"
            "If caller says yes, confirm, or go ahead, "
            "classify as CRUD confirmation.\n\n"
        )

    context_prompt += (
        f'Latest caller utterance:\n"{cleaned}"\n\n'
        "Analyze and classify."
    )

    # 4. Call Groq intent model
    try:
        structured_llm = _get_intent_llm()

        result: IntentAnalysisResult = await invoke_groq_with_429_guard(
            lambda: structured_llm.ainvoke([
                SystemMessage(content=INTENT_ANALYSIS_SYSTEM_PROMPT),
                HumanMessage(content=context_prompt),
            ]),
            role="intent",
            is_final_response=False,
        )

        elapsed_ms = (time.perf_counter() - started) * 1000.0
        print(
            f"[LATENCY] Intent analysis: "
            f"{elapsed_ms / 1000.0:.3f}s"
        )

        return result

    except Exception as exc:
        print(
            f"[LATENCY] Intent analysis failed after "
            f"{time.perf_counter() - started:.3f}s"
        )

        logger.warning(
            "LLM intent analysis failed: %r; using fallback classifier",
            exc,
        )

        # 5. Safe fallback
        return _fallback_rule_classifier(cleaned, pending_action)

def _fallback_rule_classifier(
    text: str,
    pending_action: Optional[dict[str, Any]] = None,
) -> IntentAnalysisResult:
    """Fast, safe fallback if LLM request encounters a network/timeout issue."""
    lower = text.lower()

    if pending_action:
        if any(w in lower for w in ["yes", "confirm", "sure", "okay", "ok", "proceed", "go ahead"]):
            return IntentAnalysisResult(
                route="crud",
                intent="confirmation",
            )
        if any(w in lower for w in ["no", "cancel", "stop", "don't", "abort"]):
            return IntentAnalysisResult(
                route="crud",
                intent="cancellation_intent",
            )

    crud_words = [
        "doctor", "dr.", "appointment", "book", "schedule", "reschedule",
        "cancel", "slot", "available", "cardiologist", "dermatologist",
        "neurologist", "orthopedic", "pediatrician", "profile", "timing", "timings"
    ]
    if any(w in lower for w in crud_words):
        return IntentAnalysisResult(route="crud", intent="check_availability")

    rag_words = [
        "where", "location", "address", "visit", "hours", "policy", "faq",
        "service", "facility", "fee", "cost", "charge", "department", "contact",
        "phone", "emergency", "ward", "icu", "canteen", "pharmacy"
    ]
    if any(w in lower for w in rag_words):
        return IntentAnalysisResult(route="rag", intent="hospital_faq")

    return IntentAnalysisResult(route="conversational", intent="general_chat")

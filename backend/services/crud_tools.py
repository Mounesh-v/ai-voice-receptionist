"""NLP-driven hospital database CRUD tools for Groq GPT-OSS-120B and LangGraph.

All database operations are exposed strictly as predefined, Pydantic-validated
tools bound to the authenticated caller's identity. The LLM never receives
direct MongoDB access and cannot execute arbitrary queries. Sensitive write
operations (CREATE, UPDATE, DELETE) require explicit user confirmation via
Redis-backed pending action state.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timedelta, timezone
import json
import logging
import re
import time as _time
from typing import Any, Literal, Optional
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langchain_groq import ChatGroq
from pydantic import BaseModel, Field

from api.appointments import (
    AppointmentCreate,
    cancel_appointment_record,
    create_appointment_record,
    get_scheduled_appointments,
    reschedule_appointment_record,
)
from config import (
    CONFIRMATION_TTL_SECONDS,
    GROQ_API_KEY,
    GROQ_MAX_RETRIES,
    GROQ_MODEL,
    GROQ_REASONING_EFFORT,
    GROQ_VOICE_TIMEOUT_SECONDS,
)
from database.mongodb import get_db
from database.redis import get_redis_client
from services.appointment_tools import get_doctor_availability
from services.failsafe import classify_confirmation
from services.intake_summary import schedule_intake_summary
from services.perf_metrics import add_metric, get_groq_http_client, invoke_groq_with_429_guard
from services.stt_normalization import normalize_transcript, parse_spoken_datetime

logger = logging.getLogger(__name__)

INDIA_TZ = ZoneInfo("Asia/Kolkata")
CONFIRMATION_STATE_TTL = 600  # 10 minutes

_CRUD_SYSTEM_PROMPT = (
    "You are a hospital AI voice receptionist.\n"
    "Rules:\n"
    "- Never invent doctor IDs, appointment IDs, or slots; look them up with READ tools first.\n"
    "- Never execute write tools (book/reschedule/cancel) with confirmed=True until the user explicitly confirms. "
    "If a tool returns 'confirmation_required', ask the user to confirm the details.\n"
    "- If the caller asks about info they shared earlier (name, allergies, preferences), answer from history/facts.\n"
    "- Reply in 1-2 short spoken sentences. No markdown, lists, emojis, or URLs; write times and dates speakably."
)


# ---------------------------------------------------------------------------
# Redis Pending Confirmation Management
# ---------------------------------------------------------------------------

def _pending_action_key(conversation_id: str) -> str:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", conversation_id)
    return f"pending_crud_action:{safe_id}"


async def get_pending_action(conversation_id: str) -> Optional[dict[str, Any]]:
    """Retrieve any non-expired pending write action awaiting user confirmation."""
    if not conversation_id:
        return None
    try:
        redis = await get_redis_client()
        raw = await redis.get(_pending_action_key(conversation_id))
        if not raw:
            return None
        data = json.loads(raw)
        exp = data.get("expires_at")
        if exp:
            exp_dt = datetime.fromisoformat(exp)
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) >= exp_dt:
                await redis.delete(_pending_action_key(conversation_id))
                return None
        return data
    except Exception as exc:
        logger.warning("Failed to get pending action: %r", exc)
        return None


async def save_pending_action(conversation_id: str, action_data: dict[str, Any]) -> None:
    """Save a pending write action awaiting confirmation into Redis with expires_at."""
    if not conversation_id:
        return
    try:
        payload = dict(action_data)
        payload["expires_at"] = (
            datetime.now(timezone.utc) + timedelta(seconds=CONFIRMATION_TTL_SECONDS)
        ).isoformat()
        redis = await get_redis_client()
        await redis.set(
            _pending_action_key(conversation_id),
            json.dumps(payload),
            ex=CONFIRMATION_TTL_SECONDS,
        )
    except Exception as exc:
        logger.warning("Failed to save pending action: %r", exc)


async def clear_pending_action(conversation_id: str) -> None:
    """Clear pending confirmation state once executed or cancelled."""
    if not conversation_id:
        return
    try:
        redis = await get_redis_client()
        await redis.delete(_pending_action_key(conversation_id))
    except Exception as exc:
        logger.warning("Failed to clear pending action: %r", exc)


# ---------------------------------------------------------------------------
# Helpers (Timezone, Date Parsing, Doctor Search)
# ---------------------------------------------------------------------------

def parse_local_datetime(date_str: str, time_str: str) -> datetime:
    """Parse date and time strings into a timezone-aware datetime in IST."""
    d = date.fromisoformat(date_str.strip())
    
    t_str = time_str.strip()
    match_12 = re.match(r"^(\d{1,2}):(\d{2})\s*(am|pm)$", t_str, re.IGNORECASE)
    match_24 = re.match(r"^(\d{1,2}):(\d{2})$", t_str)
    
    if match_12:
        hour = int(match_12.group(1))
        minute = int(match_12.group(2))
        meridiem = match_12.group(3).lower()
        if meridiem == "pm" and hour < 12:
            hour += 12
        elif meridiem == "am" and hour == 12:
            hour = 0
    elif match_24:
        hour = int(match_24.group(1))
        minute = int(match_24.group(2))
    else:
        # Fallback to standard strptime
        try:
            dt = datetime.strptime(t_str, "%H:%M")
            hour, minute = dt.hour, dt.minute
        except ValueError:
            dt = datetime.strptime(t_str, "%I:%M %p")
            hour, minute = dt.hour, dt.minute

    # India offset timezone
    offset = timedelta(hours=5, minutes=30)
    local_tz = timezone(offset)
    return datetime.combine(d, time(hour, minute), tzinfo=local_tz)


def _find_doctors_sync(specialization: Optional[str] = None, doctor_name: Optional[str] = None) -> list[dict]:
    """Synchronous doctor lookup from MongoDB."""
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="MongoDB connection unavailable")
    
    query: dict[str, Any] = {"available": True}
    if specialization and specialization.strip():
        query["specialization"] = {
            "$regex": re.escape(specialization.strip()),
            "$options": "i",
        }
    if doctor_name and doctor_name.strip():
        query["name"] = {
            "$regex": re.escape(doctor_name.strip()),
            "$options": "i",
        }

    doctors = []
    for doc in db["doctors"].find(query):
        doctors.append({
            "doctor_id": doc.get("doctor_id", ""),
            "name": doc.get("name", ""),
            "specialization": doc.get("specialization", ""),
            "qualification": doc.get("qualification"),
            "experience": doc.get("experience"),
        })
    return doctors


# ---------------------------------------------------------------------------
# Pydantic Input Schemas (strict validation for LLM tool arguments)
# ---------------------------------------------------------------------------

class CheckDoctorAvailabilityInput(BaseModel):
    """Input for looking up doctors and their available slots (READ)."""

    doctor_name: Optional[str] = Field(
        default=None,
        description="Doctor's name or partial name, e.g. 'Sharma'.",
    )
    department: Optional[str] = Field(
        default=None,
        description="Medical specialty or department, e.g. 'Cardiology'.",
    )
    date: Optional[str] = Field(
        default=None,
        description="Target date in YYYY-MM-DD format.",
    )


class GetDoctorDetailsInput(BaseModel):
    """Input for retrieving detailed profile, qualifications, experience, and timings of a doctor."""

    doctor_id: Optional[str] = Field(default=None, description="Doctor ID if known.")
    doctor_name: Optional[str] = Field(default=None, description="Doctor's name or partial name.")


class GetPatientProfileInput(BaseModel):
    """Input for retrieving the authenticated caller's patient profile."""
    pass


class UpdatePatientProfileInput(BaseModel):
    """Input for updating the authenticated caller's contact details."""

    phone: Optional[str] = Field(default=None, description="New phone number.")
    address: Optional[str] = Field(default=None, description="New address.")
    emergency_contact: Optional[str] = Field(default=None, description="New emergency contact name or number.")


class LookupAppointmentsInput(BaseModel):
    """Input for looking up the authenticated user's appointments (READ)."""

    status: Literal["scheduled", "cancelled", "completed", "all"] = Field(
        default="scheduled",
        description="Filter appointments by status.",
    )


class BookAppointmentInput(BaseModel):
    """Input for booking a new appointment (CREATE)."""

    doctor_id: str = Field(..., min_length=1, description="Doctor ID from availability lookup.")
    appointment_date: str = Field(..., description="Appointment date in YYYY-MM-DD format.")
    appointment_time: str = Field(..., description="Appointment time, e.g. '10:30' or '10:30 AM'.")
    department: Optional[str] = Field(default=None, description="Department or medical specialty.")
    reason: Optional[str] = Field(default=None, description="Reason for the visit.")
    confirmed: bool = Field(
        default=False,
        description="Must be True only after the user explicitly confirms the booking.",
    )


class RescheduleAppointmentInput(BaseModel):
    """Input for rescheduling an existing appointment (UPDATE)."""

    appointment_id: str = Field(..., min_length=1, description="Existing appointment ID.")
    new_date: str = Field(..., description="New date in YYYY-MM-DD format.")
    new_time: str = Field(..., description="New time, e.g. '14:00' or '02:00 PM'.")
    confirmed: bool = Field(
        default=False,
        description="Must be True only after the user explicitly confirms the reschedule.",
    )


class CancelAppointmentInput(BaseModel):
    """Input for cancelling an existing appointment (DELETE)."""

    appointment_id: str = Field(..., min_length=1, description="Existing appointment ID.")
    reason: Optional[str] = Field(default=None, description="Optional cancellation reason.")
    confirmed: bool = Field(
        default=False,
        description="Must be True only after the user explicitly confirms the cancellation.",
    )


# ---------------------------------------------------------------------------
# Tool Factory (binds authenticated user context; enforces auth & confirmation)
# ---------------------------------------------------------------------------

def _get_doctors_name_map() -> dict[str, str]:
    mapping: dict[str, str] = {}
    try:
        db = get_db()
        if db is not None:
            for d in db["doctors"].find({}, {"doctor_id": 1, "name": 1}):
                name = str(d.get("name") or "").strip()
                if not name:
                    continue
                if d.get("doctor_id"):
                    mapping[str(d["doctor_id"])] = name
                mapping[str(d["_id"])] = name
    except Exception:
        pass
    return mapping


def _format_appointment_for_llm(apt: dict[str, Any], docs_map: dict[str, str]) -> dict[str, Any]:
    """Format an appointment document with IST local date/time and resolved doctor_name."""
    apt_id = str(apt.get("appointment_id") or apt.get("id") or apt.get("_id") or "")
    doc_id = str(apt.get("doctor_id") or "")
    doc_name = apt.get("doctor_name") or docs_map.get(doc_id) or doc_id or "your doctor"
    date_local = apt.get("appointment_date") or ""
    time_local = apt.get("appointment_time") or ""
    iso_start = apt.get("appointment_start")
    if iso_start:
        try:
            dt_ist = datetime.fromisoformat(str(iso_start)).astimezone(INDIA_TZ)
            date_local = dt_ist.strftime("%B %d, %Y")
            time_local = dt_ist.strftime("%I:%M %p").lstrip("0")
        except Exception:
            pass
    return {
        "appointment_id": apt_id,
        "doctor_id": doc_id,
        "doctor_name": doc_name,
        "service": apt.get("service"),
        "date": date_local,
        "time": time_local,
        "timezone": "IST",
        "status": apt.get("status"),
    }


def build_hospital_crud_tools(
    *,
    user_id: Optional[str],
    user_name: str = "",
    user_email: str = "",
    user_role: str = "patient",
    conversation_id: str = "",
    confirm_granted: bool = False,
) -> list[StructuredTool]:
    """Create predefined MongoDB CRUD tools bound to the authenticated caller."""

    def _require_auth() -> Optional[dict[str, Any]]:
        if not user_id or not str(user_id).strip():
            return {
                "status": "unauthorized",
                "message": "Authentication is required to access or modify hospital records.",
            }
        return None

    async def check_doctor_availability_tool(
        doctor_name: Optional[str] = None,
        department: Optional[str] = None,
        date: Optional[str] = None,
    ) -> str:
        """Search doctors by name/department and optionally check available slots on a date."""
        try:
            doctors = await asyncio.to_thread(
                _find_doctors_sync,
                specialization=department,
                doctor_name=doctor_name,
            )
            if not doctors:
                return json.dumps({"status": "not_found", "doctors": [], "message": "No matching doctors found."})

            results = []
            for doc in doctors[:5]:
                doc_id = str(doc.get("doctor_id") or "")
                entry: dict[str, Any] = {
                    "doctor_id": doc_id,
                    "name": doc.get("name", ""),
                    "department": doc.get("specialization") or "",
                }
                if date and doc_id:
                    try:
                        target_d = datetime.strptime(date.strip(), "%Y-%m-%d").date()
                        avail = await asyncio.to_thread(
                            get_doctor_availability,
                            doctor_id=doc_id,
                            appointment_date=target_d,
                            timezone_offset="+05:30",
                        )
                        entry["available_slots"] = [
                            s["start"] for s in avail.get("slots", []) if s.get("available")
                        ]
                    except Exception as err:
                        logger.warning("Error fetching availability for %s: %r", doc_id, err)
                results.append(entry)

            return json.dumps({"status": "ok", "doctors": results})
        except Exception as exc:
            logger.exception("check_doctor_availability_tool failed")
            return json.dumps({"status": "error", "message": str(exc)})

    async def get_doctor_details_tool(
        doctor_id: Optional[str] = None,
        doctor_name: Optional[str] = None,
    ) -> str:
        """Get full profile details (qualifications, experience, specialization, timings) for a doctor."""
        try:
            db = get_db()
            if db is None:
                return json.dumps({"status": "error", "message": "Database unavailable"})

            query: dict[str, Any] = {}
            if doctor_id:
                query["doctor_id"] = doctor_id
            elif doctor_name:
                query["name"] = {"$regex": re.escape(doctor_name.strip()), "$options": "i"}
            else:
                return json.dumps({"status": "error", "message": "Please provide a doctor name or ID"})

            doc = await asyncio.to_thread(db["doctors"].find_one, query)
            if not doc:
                return json.dumps({"status": "not_found", "message": "Doctor profile not found."})

            return json.dumps({
                "status": "ok",
                "doctor": {
                    "doctor_id": doc.get("doctor_id"),
                    "name": doc.get("name"),
                    "specialization": doc.get("specialization"),
                    "qualification": doc.get("qualification"),
                    "experience_years": doc.get("experience"),
                    "working_hours": "09:00 AM - 05:00 PM (Monday to Saturday)",
                    "available": doc.get("available", True),
                }
            })
        except Exception as exc:
            logger.exception("get_doctor_details_tool failed")
            return json.dumps({"status": "error", "message": str(exc)})

    async def get_patient_profile_tool() -> str:
        """Get the authenticated caller's own patient profile details."""
        if auth_err := _require_auth():
            return json.dumps(auth_err)

        try:
            db = get_db()
            if db is None:
                return json.dumps({"status": "error", "message": "Database unavailable"})

            profile = await asyncio.to_thread(db["customer_profiles"].find_one, {"user_id": str(user_id)}) or {}
            return json.dumps({
                "status": "ok",
                "patient": {
                    "name": user_name or "Patient",
                    "email": user_email or "",
                    "phone": profile.get("phone", "Not provided"),
                    "address": profile.get("address", "Not provided"),
                    "emergency_contact": profile.get("emergency_contact", "Not provided"),
                }
            })
        except Exception as exc:
            logger.exception("get_patient_profile_tool failed")
            return json.dumps({"status": "error", "message": str(exc)})

    async def update_patient_profile_tool(
        phone: Optional[str] = None,
        address: Optional[str] = None,
        emergency_contact: Optional[str] = None,
    ) -> str:
        """Update contact details (phone, address, emergency contact) for the authenticated caller."""
        if auth_err := _require_auth():
            return json.dumps(auth_err)

        try:
            db = get_db()
            if db is None:
                return json.dumps({"status": "error", "message": "Database unavailable"})

            updates: dict[str, Any] = {}
            if phone:
                updates["phone"] = phone.strip()
            if address:
                updates["address"] = address.strip()
            if emergency_contact:
                updates["emergency_contact"] = emergency_contact.strip()

            if not updates:
                return json.dumps({"status": "error", "message": "No update fields provided."})

            updates["updated_at"] = datetime.now(timezone.utc).isoformat()
            await asyncio.to_thread(
                db["customer_profiles"].update_one,
                {"user_id": str(user_id)},
                {"$set": {**updates, "user_id": str(user_id)}, "$setOnInsert": {"created_at": datetime.now(timezone.utc).isoformat()}},
                upsert=True,
            )
            return json.dumps({"status": "updated", "message": "Your profile information has been successfully updated."})
        except Exception as exc:
            logger.exception("update_patient_profile_tool failed")
            return json.dumps({"status": "error", "message": str(exc)})

    async def lookup_appointments_tool(
        status: Literal["scheduled", "cancelled", "completed", "all"] = "scheduled",
    ) -> str:
        """Look up appointments belonging to the authenticated user."""
        if auth_err := _require_auth():
            return json.dumps(auth_err)

        try:
            if status == "scheduled":
                appointments = await asyncio.to_thread(
                    get_scheduled_appointments,
                    user_id=str(user_id),
                )
            else:
                def _fetch_all_appts():
                    db = get_db()
                    if db is None:
                        return []
                    q: dict[str, Any] = {"user_id": str(user_id)}
                    if status != "all":
                        q["status"] = status
                    docs = db["appointments"].find(q).sort("appointment_start", -1).limit(20)
                    return [{k: v for k, v in d.items() if k != "_id"} for d in docs]

                appointments = await asyncio.to_thread(_fetch_all_appts)
            docs_map = await asyncio.to_thread(_get_doctors_name_map)
            formatted = [_format_appointment_for_llm(a, docs_map) for a in (appointments or [])]
            return json.dumps({"status": "ok", "appointments": formatted})
        except HTTPException as exc:
            return json.dumps({"status": "error", "message": exc.detail})
        except Exception as exc:
            logger.exception("lookup_appointments_tool failed")
            return json.dumps({"status": "error", "message": str(exc)})

    async def book_appointment_tool(
        doctor_id: str,
        appointment_date: str,
        appointment_time: str,
        department: Optional[str] = None,
        reason: Optional[str] = None,
        confirmed: bool = False,
    ) -> str:
        """Book a new hospital appointment after explicit user confirmation."""
        if auth_err := _require_auth():
            return json.dumps(auth_err)

        # Reject past dates/times and non-30-min boundaries BEFORE asking for confirmation.
        try:
            check_dt = parse_local_datetime(appointment_date, appointment_time)
            if check_dt.minute not in (0, 30) or check_dt.second != 0:
                return json.dumps({
                    "status": "error",
                    "message": "Appointments must start on a 30-minute boundary (:00 or :30).",
                })
            if check_dt <= datetime.now(INDIA_TZ):
                return json.dumps({
                    "status": "error",
                    "message": "That time has already passed. Please choose an upcoming 30-minute time slot.",
                })
        except HTTPException as exc:
            return json.dumps({"status": "error", "message": exc.detail})

        if not (confirmed and confirm_granted):
            action_data = {
                "action": "book_appointment",
                "doctor_id": doctor_id,
                "appointment_date": appointment_date,
                "appointment_time": appointment_time,
                "department": department,
                "reason": reason,
            }
            if conversation_id:
                await save_pending_action(conversation_id, action_data)

            return json.dumps({
                "status": "confirmation_required",
                "action": "book_appointment",
                "details": action_data,
                "message": (
                    f"Let me confirm: book a {department or 'consultation'} appointment "
                    f"with doctor {doctor_id} on {appointment_date} at {appointment_time}. "
                    "Is that correct?"
                ),
            })

        pending_now = await get_pending_action(conversation_id) if conversation_id else None
        if not pending_now or pending_now.get("action") != "book_appointment":
            return json.dumps({
                "status": "confirmation_required",
                "action": "book_appointment",
                "message": "No active confirmed booking request found. Please confirm the details first.",
            })

        try:
            parsed_start = parse_local_datetime(appointment_date, appointment_time)
            service_name = department or reason or "General consultation"
            
            payload = AppointmentCreate(
                doctor_id=doctor_id,
                service=service_name,
                appointment_start=parsed_start,
                reason=reason or "General consultation",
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
                    department=department or "General consultation",
                    reason=reason or department or "",
                    initial_utterance=reason or "",
                    doctor_name="",
                )
            if conversation_id:
                await clear_pending_action(conversation_id)
            return json.dumps({"status": "created", "appointment": created})
        except HTTPException as exc:
            return json.dumps({"status": "error", "message": exc.detail})
        except Exception as exc:
            logger.exception("book_appointment_tool failed")
            return json.dumps({"status": "error", "message": str(exc)})

    async def reschedule_appointment_tool(
        appointment_id: str,
        new_date: str,
        new_time: str,
        confirmed: bool = False,
    ) -> str:
        """Reschedule an existing appointment owned by the authenticated user."""
        if auth_err := _require_auth():
            return json.dumps(auth_err)

        # Reject past dates/times and non-30-min boundaries BEFORE asking for confirmation.
        try:
            check_dt = parse_local_datetime(new_date, new_time)
            if check_dt.minute not in (0, 30) or check_dt.second != 0:
                return json.dumps({
                    "status": "error",
                    "message": "Appointments must start on a 30-minute boundary (:00 or :30).",
                })
            if check_dt <= datetime.now(INDIA_TZ):
                return json.dumps({
                    "status": "error",
                    "message": "That time has already passed. Please choose an upcoming 30-minute time slot.",
                })
        except HTTPException as exc:
            return json.dumps({"status": "error", "message": exc.detail})

        if not (confirmed and confirm_granted):
            action_data = {
                "action": "reschedule_appointment",
                "appointment_id": appointment_id,
                "new_date": new_date,
                "new_time": new_time,
            }
            if conversation_id:
                await save_pending_action(conversation_id, action_data)

            return json.dumps({
                "status": "confirmation_required",
                "action": "reschedule_appointment",
                "details": action_data,
                "message": (
                    f"Let me confirm: reschedule your appointment to {new_date} at {new_time}. "
                    "Is that correct?"
                ),
            })

        pending_now = await get_pending_action(conversation_id) if conversation_id else None
        if not pending_now or pending_now.get("action") != "reschedule_appointment":
            return json.dumps({
                "status": "confirmation_required",
                "action": "reschedule_appointment",
                "message": "No active confirmed reschedule request found. Please confirm the new date and time first.",
            })

        try:
            parsed_start = parse_local_datetime(new_date, new_time)
            updated = await asyncio.to_thread(
                reschedule_appointment_record,
                appointment_id=appointment_id,
                new_start=parsed_start,
                user_id=str(user_id),
                role=user_role,
            )
            if conversation_id:
                await clear_pending_action(conversation_id)
            return json.dumps({"status": "updated", "appointment": updated})
        except HTTPException as exc:
            return json.dumps({"status": "error", "message": exc.detail})
        except Exception as exc:
            logger.exception("reschedule_appointment_tool failed")
            return json.dumps({"status": "error", "message": str(exc)})

    async def cancel_appointment_tool(
        appointment_id: str,
        reason: Optional[str] = None,
        confirmed: bool = False,
    ) -> str:
        """Cancel an existing appointment owned by the authenticated user."""
        if auth_err := _require_auth():
            return json.dumps(auth_err)

        if not (confirmed and confirm_granted):
            action_data = {
                "action": "cancel_appointment",
                "appointment_id": appointment_id,
                "reason": reason,
            }
            if conversation_id:
                await save_pending_action(conversation_id, action_data)

            return json.dumps({
                "status": "confirmation_required",
                "action": "cancel_appointment",
                "details": action_data,
                "message": (
                    f"Let me confirm: cancel appointment {appointment_id}. "
                    "Is that correct?"
                ),
            })

        pending_now = await get_pending_action(conversation_id) if conversation_id else None
        if not pending_now or pending_now.get("action") != "cancel_appointment":
            return json.dumps({
                "status": "confirmation_required",
                "action": "cancel_appointment",
                "message": "No active confirmed cancellation request found. Please confirm first.",
            })

        try:
            cancelled = await asyncio.to_thread(
                cancel_appointment_record,
                appointment_id=appointment_id,
                user_id=str(user_id),
                role=user_role,
            )
            if conversation_id:
                await clear_pending_action(conversation_id)
            return json.dumps({"status": "cancelled", "appointment": cancelled})
        except HTTPException as exc:
            return json.dumps({"status": "error", "message": exc.detail})
        except Exception as exc:
            logger.exception("cancel_appointment_tool failed")
            return json.dumps({"status": "error", "message": str(exc)})

    return [
        StructuredTool.from_function(
            coroutine=check_doctor_availability_tool,
            name="check_doctor_availability",
            description="Search doctors by name or department and check available slots on a date (READ).",
            args_schema=CheckDoctorAvailabilityInput,
        ),
        StructuredTool.from_function(
            coroutine=get_doctor_details_tool,
            name="get_doctor_details",
            description="Get doctor profile, qualifications, experience, and working hours (READ).",
            args_schema=GetDoctorDetailsInput,
        ),
        StructuredTool.from_function(
            coroutine=get_patient_profile_tool,
            name="get_patient_profile",
            description="View authenticated patient's profile and contact details (READ).",
            args_schema=GetPatientProfileInput,
        ),
        StructuredTool.from_function(
            coroutine=update_patient_profile_tool,
            name="update_patient_profile",
            description="Update authenticated patient's phone, address, or emergency contact (UPDATE).",
            args_schema=UpdatePatientProfileInput,
        ),
        StructuredTool.from_function(
            coroutine=lookup_appointments_tool,
            name="lookup_appointments",
            description="Look up the authenticated user's appointments (READ).",
            args_schema=LookupAppointmentsInput,
        ),
        StructuredTool.from_function(
            coroutine=book_appointment_tool,
            name="book_appointment",
            description="Book a new appointment for the authenticated user (CREATE). Requires confirmed=True.",
            args_schema=BookAppointmentInput,
        ),
        StructuredTool.from_function(
            coroutine=reschedule_appointment_tool,
            name="reschedule_appointment",
            description="Reschedule an existing appointment (UPDATE). Requires confirmed=True.",
            args_schema=RescheduleAppointmentInput,
        ),
        StructuredTool.from_function(
            coroutine=cancel_appointment_tool,
            name="cancel_appointment",
            description="Cancel an existing appointment (DELETE). Requires confirmed=True.",
            args_schema=CancelAppointmentInput,
        ),
    ]


# ---------------------------------------------------------------------------
# Groq GPT-OSS-120B Tool-Calling Turn Runner
# ---------------------------------------------------------------------------



_AVAILABILITY_RE = re.compile(
    r"\b(availab\w*|slots?|timings?|schedule)\b|"
    r"(उपलब्ध|स्लॉट|ಲಭ್ಯ|ಸ್ಲಾಟ್)",
    re.I,
)
_WRITE_ACTION_RE = re.compile(
    r"\b(book|schedule|make|cancel|reschedule|postpone|move)\b|"
    r"(बुक|रद्द|कैंसल|रीशेड्यूल|ಬುಕ್|ರದ್ದು|ಕ್ಯಾನ್ಸಲ್)",
    re.I,
)
_SPEC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Cardiology": ("cardiologist", "cardiologists", "cardiology", "heart"),
    "Dermatology": ("dermatologist", "dermatologists", "dermatology", "skin"),
    "Neurology": ("neurologist", "neurologists", "neurology", "brain"),
    "Orthopedics": ("orthopedic", "orthopedics", "orthopaedic", "bone"),
    "Pediatrics": ("pediatrician", "pediatricians", "pediatrics", "child"),
    "General Physician": ("general physician", "physician", "physicians", "general medicine"),
}


def try_deterministic_availability(transcript: str, language: str = "en-IN") -> Optional[str]:
    """Resolve doctor availability directly from MongoDB without an LLM call.

    Returns a templated spoken reply in en-IN/hi-IN/kn-IN when both the doctor
    (or specialization) and date resolve deterministically; otherwise returns None
    so the caller falls back to the existing LLM CRUD flow.
    """
    text = (transcript or "").strip()
    if not text or not _AVAILABILITY_RE.search(text) or _WRITE_ACTION_RE.search(text):
        return None

    now_ist = datetime.now(INDIA_TZ)
    parsed_dt = parse_spoken_datetime(text, now=now_ist)
    explicit_date = bool(parsed_dt.get("date"))
    if explicit_date:
        try:
            target_date = date.fromisoformat(parsed_dt["date"])
        except ValueError:
            return None
    else:
        # No date mentioned -> check today during clinic hours, else tomorrow
        target_date = now_ist.date() + timedelta(days=1) if now_ist.hour >= 17 else now_ist.date()

    t0 = _time.perf_counter()
    try:
        db = get_db()
        if db is None:
            return None

        doctors = list(
            db["doctors"].find(
                {"available": True},
                {"doctor_id": 1, "name": 1, "specialization": 1},
            )
        )
        if not doctors:
            return None

        doc_names = [str(d.get("name") or "").strip() for d in doctors if d.get("name")]
        norm = normalize_transcript(text, doctor_names=doc_names)
        if norm.get("ambiguous_doctors"):
            opts = " or ".join(norm["ambiguous_doctors"][:2])
            if language == "hi-IN":
                return f"माफ़ कीजिए, क्या आप {opts} के बारे में पूछ रहे हैं?"
            if language == "kn-IN":
                return f"ಕ್ಷಮಿಸಿ, ನೀವು {opts} ಅವರ ಬಗ್ಗೆ ಕೇಳುತ್ತಿದ್ದೀರಾ?"
            return f"Sorry, did you mean {opts}?"

        matched_docs: list[dict[str, Any]] = []
        lower_norm = norm["text"].lower()
        for d in doctors:
            dname = str(d.get("name") or "").strip()
            if dname and dname.lower() in lower_norm:
                matched_docs.append(d)

        is_general_all = False
        if not matched_docs:
            lower_text = text.lower()
            matched_specs = [
                spec for spec, kws in _SPEC_KEYWORDS.items()
                if any(kw in lower_text for kw in kws)
            ]
            if matched_specs:
                for d in doctors:
                    spec = str(d.get("specialization") or "").strip()
                    if any(ms.lower() in spec.lower() or spec.lower() in ms.lower() for ms in matched_specs):
                        matched_docs.append(d)
            elif re.search(r"\b(doct\w*|dr\.?)\b", lower_text) or any(w in lower_text for w in ("डॉक्टर", "ಡಾಕ್ಟರ್", "ವೈದ್ಯರು")):
                # General / "all doctors" availability query
                matched_docs = doctors
                is_general_all = True
            else:
                return None

        if not matched_docs:
            date_spoken = target_date.strftime("%B %d")
            if language == "hi-IN":
                return f"{date_spoken} के लिए इस विभाग में कोई डॉक्टर उपलब्ध नहीं दिख रहे हैं।"
            if language == "kn-IN":
                return f"{date_spoken} ರಂದು ಈ ವಿಭಾಗದಲ್ಲಿ ಯಾವುದೇ ವೈದ್ಯರು ಲಭ್ಯವಿಲ್ಲ."
            return f"I couldn't find any available doctors in that department for {date_spoken}."

        def _collect_summaries(check_date: date) -> list[str]:
            out: list[str] = []
            max_slots_per_doc = 2 if is_general_all and len(matched_docs) > 2 else 3
            for d in matched_docs:
                doc_id = str(d.get("doctor_id") or d["_id"])
                avail = get_doctor_availability(doc_id, check_date)
                raw_slots = [
                    s["start"] for s in (avail.get("slots") or []) if s.get("available")
                ]
                if raw_slots:
                    readable_slots = []
                    for iso_s in raw_slots[:max_slots_per_doc]:
                        try:
                            dt_local = datetime.fromisoformat(iso_s).astimezone(INDIA_TZ)
                            readable_slots.append(dt_local.strftime("%I:%M %p").lstrip("0"))
                        except Exception:
                            readable_slots.append(iso_s)
                    sample_slots = ", ".join(readable_slots)
                    spec = str(d.get("specialization") or "").strip()
                    label = f"{d.get('name')} ({spec})" if (is_general_all and spec) else str(d.get("name"))
                    out.append(f"{label} at {sample_slots}")
            return out

        summaries = _collect_summaries(target_date)
        if not summaries and not explicit_date and target_date == now_ist.date():
            # Today's slots are full/ended -> automatically check tomorrow
            target_date = now_ist.date() + timedelta(days=1)
            summaries = _collect_summaries(target_date)

        date_spoken = target_date.strftime("%B %d")
        if not summaries:
            if language == "hi-IN":
                return f"{date_spoken} को कोई खाली स्लॉट उपलब्ध नहीं है।"
            if language == "kn-IN":
                return f"{date_spoken} ರಂದು ಯಾವುದೇ ಖಾಲಿ ಸ್ಲಾಟ್ ಲಭ್ಯವಿಲ್ಲ."
            return f"There are no open slots on {date_spoken}. Would you like me to check another day?"

        joined = "; ".join(summaries)
        if language == "hi-IN":
            return f"{date_spoken} को {joined} उपलब्ध हैं। क्या आप अपॉइंटमेंट बुक करना चाहेंगे?"
        if language == "kn-IN":
            return f"{date_spoken} ರಂದು {joined} ಲಭ್ಯವಿದೆ. ನೀವು ಅಪಾಯಿಂಟ್‌ಮೆಂಟ್ ಬುಕ್ ಮಾಡಲು ಬಯಸುವಿರಾ?"
        return f"On {date_spoken}, {joined} are available. Would you like to book one of these slots?"
    except Exception as exc:
        logger.warning("Deterministic availability lookup failed: %r", exc)
        return None
    finally:
        add_metric("mongo_ms", (_time.perf_counter() - t0) * 1000.0)


_INTENT_TOOL_ALLOWLIST: dict[str, set[str]] = {
    "booking": {"get_doctor_details", "check_doctor_availability", "book_appointment"},
    "cancel": {"lookup_appointments", "cancel_appointment"},
    "reschedule": {"lookup_appointments", "check_doctor_availability", "reschedule_appointment"},
    "availability": {"get_doctor_details", "check_doctor_availability"},
    "read": {"lookup_appointments", "get_doctor_details", "get_patient_profile"},
}


def detect_crud_sub_intent(transcript: str) -> Optional[str]:
    text = (transcript or "").lower()
    if any(w in text for w in ("cancel", "रद्द", "कैंसल", "ರದ್ದು", "ಕ್ಯಾನ್ಸಲ್")):
        return "cancel"
    if any(w in text for w in ("reschedule", "postpone", "move", "रीशेड्यूल", "ಬದಲಾಯಿಸಿ")):
        return "reschedule"
    if any(w in text for w in ("book", "schedule", "make an appointment", "बुक", "ಬುಕ್")):
        return "booking"
    if any(w in text for w in ("availab", "slot", "उपलब्ध", "स्लॉट", "ಲಭ್ಯ", "ಸ್ಲಾಟ್")):
        return "availability"
    if any(
        w in text
        for w in (
            "my appointment",
            "what appointment",
            "which appointment",
            "show appointment",
            "do i have",
            "check my",
            "appointment status",
            "which doctor",
            "what doctor",
            "list doctor",
            "who are the doctor",
            "doctors do you have",
            "doctors for",
        )
    ):
        return "read"
    return None


async def run_crud_agent_turn(
    transcript: str,
    *,
    user_id: Optional[str],
    user_name: str = "",
    user_email: str = "",
    user_role: str = "patient",
    conversation_id: str = "",
    history: Optional[list[dict[str, str]]] = None,
    facts: Optional[list[str]] = None,
    intent_hint: Optional[str] = None,
    language: str = "en-IN",
    language_name: str = "",
    max_iterations: int = 4,
) -> str:
    """Run one natural-language CRUD turn using Groq GPT-OSS-120B with bound tools."""
    # Check if there is an active pending write action in Redis awaiting confirmation
    pending = await get_pending_action(conversation_id) if conversation_id else None
    confirm_granted = False
    if pending:
        kind = classify_confirmation(transcript)
        if kind == "negative":
            await clear_pending_action(conversation_id)
            return "No problem, I have not made any changes. How else can I help you?"
        if kind == "affirmative":
            confirm_granted = True
            # Deterministic cancellation execution (prevents LLM hallucination)
            if pending.get("action") == "cancel_appointment" and user_id and pending.get("appointment_id"):
                try:
                    await asyncio.to_thread(
                        cancel_appointment_record,
                        appointment_id=str(pending["appointment_id"]),
                        user_id=str(user_id),
                        role=user_role,
                    )
                    await clear_pending_action(conversation_id)
                    doc_name = pending.get("doctor_name") or "your doctor"
                    date_s = pending.get("date") or ""
                    time_s = pending.get("time") or ""
                    when = f" on {date_s} at {time_s}" if (date_s and time_s) else ""
                    return f"Your appointment with {doc_name}{when} has been cancelled."
                except HTTPException as exc:
                    await clear_pending_action(conversation_id)
                    return str(exc.detail)
                except Exception as exc:
                    logger.warning("Deterministic cancel failed: %r", exc)

    all_tools = build_hospital_crud_tools(
        user_id=user_id,
        user_name=user_name,
        user_email=user_email,
        user_role=user_role,
        conversation_id=conversation_id,
        confirm_granted=confirm_granted,
    )
    allow = _INTENT_TOOL_ALLOWLIST.get(intent_hint or "")
    tools = [t for t in all_tools if t.name in allow] if allow else all_tools
    tool_map = {t.name: t for t in tools}

    system_prompt = _CRUD_SYSTEM_PROMPT
    if language and language != "en-IN":
        lang_label = language_name or (
            "Hindi" if language == "hi-IN" else ("Kannada" if language == "kn-IN" else language)
        )
        system_prompt += (
            f"\n- IMPORTANT: Reply strictly in {lang_label} ({language}) using native script. "
            "Do NOT reply in English."
        )

    # Collapse 2 LLM calls into 0-1 calls by pre-fetching compact context for the routed intent.
    if not pending and intent_hint in ("cancel", "reschedule") and user_id:
        t_pre0 = _time.perf_counter()
        try:
            appts = await asyncio.to_thread(get_scheduled_appointments, str(user_id))
            if intent_hint == "cancel" and not appts:
                return "You don't have any upcoming scheduled appointments to cancel. How else can I help you?"
            if appts:
                docs_map = await asyncio.to_thread(_get_doctors_name_map)
                compact_appts = [_format_appointment_for_llm(a, docs_map) for a in appts[:5]]

                # Deterministic cancel confirmation: save pending_action so Turn 2 executes real DB cancellation
                if intent_hint == "cancel" and conversation_id:
                    lower_t = (transcript or "").lower()
                    target = None
                    for c_apt in compact_appts:
                        dname = (c_apt.get("doctor_name") or "").lower()
                        no_dr = dname.replace("dr.", "").strip()
                        if dname and (dname in lower_t or (no_dr and no_dr in lower_t)):
                            target = c_apt
                            break
                    if target is None and len(compact_appts) == 1:
                        target = compact_appts[0]
                    if target is not None:
                        await save_pending_action(
                            conversation_id,
                            {
                                "action": "cancel_appointment",
                                "appointment_id": target["appointment_id"],
                                "doctor_name": target["doctor_name"],
                                "date": target["date"],
                                "time": target["time"],
                            },
                        )
                        return (
                            f"Let me confirm: cancel your appointment with {target['doctor_name']} "
                            f"on {target['date']} at {target['time']}. Is that correct?"
                        )

                system_prompt += f"\n\nCALLER'S SCHEDULED APPOINTMENTS (IST):\n{json.dumps(compact_appts)}"
        except Exception:
            pass
        finally:
            add_metric("mongo_ms", (_time.perf_counter() - t_pre0) * 1000.0)
    elif not pending and intent_hint in ("booking", "read", "availability"):
        t_pre0 = _time.perf_counter()
        try:
            db = get_db()
            if db is not None:
                docs = list(
                    db["doctors"]
                    .find({"available": True}, {"doctor_id": 1, "name": 1, "specialization": 1})
                    .limit(12)
                )
                if docs:
                    compact_docs = [
                        {
                            "doctor_id": str(d.get("doctor_id") or d["_id"]),
                            "name": d.get("name"),
                            "specialization": d.get("specialization"),
                        }
                        for d in docs
                    ]
                    system_prompt += f"\n\nAVAILABLE DOCTORS:\n{json.dumps(compact_docs)}"
            if intent_hint == "read" and user_id:
                appts = await asyncio.to_thread(get_scheduled_appointments, str(user_id))
                docs_map = await asyncio.to_thread(_get_doctors_name_map)
                compact_appts = [_format_appointment_for_llm(a, docs_map) for a in (appts or [])[:5]]
                system_prompt += f"\n\nCALLER'S SCHEDULED APPOINTMENTS (IST):\n{json.dumps(compact_appts)}"
        except Exception:
            pass
        finally:
            add_metric("mongo_ms", (_time.perf_counter() - t_pre0) * 1000.0)

    def _make_bound_crud_llm():
        return ChatGroq(
            model=GROQ_MODEL,
            api_key=GROQ_API_KEY,
            temperature=0.2,
            max_tokens=160,
            reasoning_effort=GROQ_REASONING_EFFORT,
            http_async_client=get_groq_http_client(),
            request_timeout=GROQ_VOICE_TIMEOUT_SECONDS,
            max_retries=GROQ_MAX_RETRIES,
        ).bind_tools(tools)
    fact_lines = [f"- {f}" for f in (facts or []) if str(f).strip()]
    if fact_lines:
        system_prompt += (
            "\n\nWHAT YOU ALREADY KNOW ABOUT THIS CALLER "
            "(from earlier conversations - use only when relevant):\n"
            + "\n".join(fact_lines)
        )
    if pending:
        system_prompt += (
            f"\n\nCURRENT PENDING ACTION AWAITING USER CONFIRMATION:\n"
            f"{json.dumps(pending)}\n"
            "If the user confirms (e.g., 'yes', 'confirm', 'go ahead'), call the corresponding tool "
            "with confirmed=True using the exact parameters above. If the user declines, clear the request."
        )

    parsed_dt = parse_spoken_datetime(transcript)
    if parsed_dt["date"] or parsed_dt["time"]:
        system_prompt += (
            f"\n\nDETERMINISTICALLY PARSED DATE/TIME (Asia/Kolkata): "
            f"date={parsed_dt['date']}, time={parsed_dt['time']}"
        )

    messages: list[Any] = [SystemMessage(content=system_prompt)]
    for msg in history or []:
        role = msg.get("role")
        content = msg.get("content", "")
        if role == "user":
            messages.append(HumanMessage(content=content))
        elif role == "assistant":
            messages.append(AIMessage(content=content))
    messages.append(HumanMessage(content=transcript))

    for _ in range(max_iterations):
        ai_msg = await invoke_groq_with_429_guard(
            lambda: _make_bound_crud_llm().ainvoke(messages),
            role="tool_loop",
            is_final_response=False,
        )
        messages.append(ai_msg)

        tool_calls = getattr(ai_msg, "tool_calls", None) or []
        if not tool_calls:
            return str(ai_msg.content or "").strip()

        for call in tool_calls:
            name = call.get("name", "")
            args = call.get("args") or {}
            call_id = call.get("id", name)
            tool = tool_map.get(name)
            if tool is None:
                result = json.dumps({"status": "error", "message": f"Unknown tool: {name}"})
            else:
                t_tool0 = _time.perf_counter()
                result = await tool.ainvoke(args)
                tool_ms = (_time.perf_counter() - t_tool0) * 1000.0
                add_metric("tool_exec_ms", tool_ms)
                add_metric("mongo_ms", tool_ms)
            messages.append(ToolMessage(content=str(result), tool_call_id=call_id))

    return "I'm sorry, I couldn't complete that request right now. Please try again."


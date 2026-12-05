import asyncio
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import logging
from typing import Any, Literal, Optional
from bson import ObjectId
from fastapi import APIRouter, HTTPException, Query, status, Depends
from pydantic import BaseModel, EmailStr, Field
from pymongo.errors import DuplicateKeyError

from config import GROQ_API_KEY, QDRANT_ENABLED, SARVAM_API_KEY, SESSION_TTL
from models.user import (
    UserRegisterRequest,
    UserResponse,
    UserRole,
    format_user_response,
)
from database.mongodb import (
    get_conversations_collection,
    get_db,
    get_messages_collection,
    get_users_collection,
)
from database.redis import create_session, get_session_ttl
from services.emergency_contacts import (
    get_emergency_contacts,
    upsert_emergency_contacts,
)
from services.security import hash_password, verify_password
from middleware.auth import require_admin, AuthenticatedUser

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["Admin (RBAC Protected)"])


@router.get(
    "/test",
    summary="RBAC verification endpoint for Admins",
    description="Accessible exclusively to authenticated users with the 'admin' role. Returns 401 if unauthenticated, 403 if role is 'user'."
)
async def admin_test(current_admin: AuthenticatedUser = Depends(require_admin)):
    return {
        "message": "Admin authorization verified successfully",
        "user": {
            "id": current_admin.user_id,
            "name": current_admin.name,
            "email": current_admin.email,
            "role": current_admin.role,
        }
    }


@router.post(
    "/create-admin",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
    summary="Controlled creation of new admin accounts",
    description="Allows an authenticated admin to securely create new staff/admin accounts with role='admin'."
)
def create_admin_account(
    payload: UserRegisterRequest,
    current_admin: AuthenticatedUser = Depends(require_admin)
):
    users = get_users_collection()
    if users is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database connection unavailable"
        )

    existing = users.find_one({"email": payload.email})
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists"
        )

    admin_doc = {
        "name": payload.name,
        "email": payload.email,
        "password_hash": hash_password(payload.password),
        "role": UserRole.ADMIN.value,
    }

    try:
        result = users.insert_one(admin_doc)
        admin_doc["_id"] = result.inserted_id
    except DuplicateKeyError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists"
        )
    except Exception as exc:
        logger.error(f"Error creating admin user: {exc}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create admin user"
        )

    safe_admin = format_user_response(admin_doc)
    return {
        "message": "Admin account created successfully",
        "user": safe_admin,
    }


# ---------------------------------------------------------------------------
# Helpers for AI Receptionist, Reports, Settings, and Admin Profile
# ---------------------------------------------------------------------------

_DEPARTMENT_COLORS = [
    "#087E8B",
    "#14283F",
    "#D3A54A",
    "#5C8D89",
    "#C65B62",
    "#6B7280",
]


def _parse_iso_dt(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _range_days(range_str: str) -> int:
    if range_str == "7d":
        return 7
    if range_str == "90d":
        return 90
    if range_str == "year":
        return 365
    return 30


def _bucket_dates(days: int) -> list[tuple[str, str]]:
    now = datetime.now(timezone.utc)
    step = 1 if days <= 7 else (5 if days <= 30 else (15 if days <= 90 else 30))
    buckets: list[tuple[str, str]] = []
    for back in range(days - 1, -1, -step):
        day = now - timedelta(days=back)
        buckets.append((day.date().isoformat(), day.strftime("%b %d")))
    return buckets


def _infer_call_purpose(transcript_text: str, has_appointment: bool) -> str:
    lower = transcript_text.lower()
    if "cancel" in lower:
        return "Appointment Cancellation"
    if has_appointment or any(k in lower for k in ("book", "appointment", "schedule")):
        return "Appointment Booking"
    if any(k in lower for k in ("available", "doctor", "specialist", "cardiolog", "dermatolog")):
        return "Doctor Availability"
    if any(k in lower for k in ("hours", "location", "address", "hospital", "emergency", "visiting")):
        return "Hospital Information"
    return "General Enquiry"


def _build_call_records(db) -> list[dict[str, Any]]:
    conversations_col = get_conversations_collection()
    messages_col = get_messages_collection()
    users_col = get_users_collection()
    if conversations_col is None or messages_col is None or db is None:
        return []

    users_by_id: dict[str, dict] = {}
    if users_col is not None:
        for u in users_col.find({}, {"password_hash": 0}):
            users_by_id[str(u["_id"])] = u

    profiles_by_id = {
        p.get("user_id"): p
        for p in db["customer_profiles"].find({})
        if p.get("user_id")
    }
    doctors_by_id = {
        d.get("doctor_id"): d
        for d in db["doctors"].find({}, {"_id": 0})
        if d.get("doctor_id")
    }

    appts_by_user: dict[str, list[dict]] = defaultdict(list)
    for appt in db["appointments"].find({}, {"_id": 0}):
        appts_by_user[str(appt.get("user_id", ""))].append(appt)

    msgs_by_conv: dict[str, list[dict]] = defaultdict(list)
    for msg in messages_col.find({}).sort("timestamp", 1):
        msgs_by_conv[str(msg.get("conversation_id", ""))].append(msg)

    calls: list[dict[str, Any]] = []
    for conv in conversations_col.find({}).sort("started_at", -1):
        conv_id = str(conv.get("_id", ""))
        user_id = str(conv.get("user_id", ""))
        user_doc = users_by_id.get(user_id, {})
        profile_doc = profiles_by_id.get(user_id, {})

        started_dt = _parse_iso_dt(conv.get("started_at")) or datetime.now(timezone.utc)
        ended_dt = _parse_iso_dt(conv.get("ended_at"))
        raw_msgs = msgs_by_conv.get(conv_id, [])

        if ended_dt and ended_dt >= started_dt:
            duration_seconds = int((ended_dt - started_dt).total_seconds())
        elif raw_msgs:
            last_dt = _parse_iso_dt(raw_msgs[-1].get("timestamp")) or started_dt
            duration_seconds = max(0, int((last_dt - started_dt).total_seconds()))
        else:
            duration_seconds = 0

        transcript = []
        assistant_replies = 0
        combined_text = []
        for msg in raw_msgs:
            role = msg.get("role", "user")
            if role == "assistant":
                assistant_replies += 1
            text = str(msg.get("content", "")).strip()
            combined_text.append(text)
            ts = _parse_iso_dt(msg.get("timestamp")) or started_dt
            transcript.append({
                "speaker": "AI Receptionist" if role == "assistant" else "Patient",
                "time": ts.strftime("%I:%M %p").lstrip("0"),
                "text": text,
            })

        matched_appt = None
        for appt in appts_by_user.get(user_id, []):
            created_dt = _parse_iso_dt(appt.get("created_at"))
            if created_dt and abs((created_dt - started_dt).total_seconds()) <= 7200:
                matched_appt = appt
                break

        appt_payload = None
        if matched_appt:
            appt_start = _parse_iso_dt(matched_appt.get("appointment_start"))
            doc_info = doctors_by_id.get(matched_appt.get("doctor_id"), {})
            appt_payload = {
                "id": matched_appt.get("appointment_id", ""),
                "date": appt_start.date().isoformat() if appt_start else "",
                "time": appt_start.strftime("%H:%M") if appt_start else "",
                "doctor": matched_appt.get("doctor_name") or doc_info.get("name") or matched_appt.get("doctor_id", ""),
                "department": matched_appt.get("department") or doc_info.get("department") or doc_info.get("specialization") or "General",
            }

        has_messages = len(transcript) > 0
        if not has_messages and conv.get("status") == "completed":
            call_status = "Missed"
        elif has_messages and assistant_replies == 0:
            call_status = "Failed"
        else:
            call_status = "Completed"

        purpose = _infer_call_purpose(" ".join(combined_text), matched_appt is not None)
        if conv.get("outcome") == "Call transferred":
            call_status = "Transferred"
            outcome = "Call transferred"
        elif matched_appt:
            outcome = "Appointment booked"
        elif call_status in ("Missed", "Failed"):
            outcome = "Unresolved query"
        else:
            outcome = "General enquiry"

        calls.append({
            "id": conv_id,
            "patientName": user_doc.get("name") or "Patient",
            "patientId": user_id,
            "phone": profile_doc.get("phone") or "Not provided",
            "date": started_dt.date().isoformat(),
            "time": started_dt.strftime("%H:%M"),
            "durationSeconds": duration_seconds,
            "purpose": purpose,
            "outcome": outcome,
            "status": call_status,
            "transcript": transcript,
            "appointment": appt_payload,
            "_started_dt": started_dt,
        })

    return calls


@router.get("/ai-receptionist")
def get_ai_receptionist_overview(
    range: Literal["7d", "30d", "90d"] = Query(default="7d"),
    current_admin: AuthenticatedUser = Depends(require_admin),
):
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Database connection unavailable")

    days = _range_days(range)
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    all_calls = _build_call_records(db)
    range_calls = [c for c in all_calls if c["_started_dt"] >= cutoff]

    total_calls = len(range_calls)
    successful_calls = sum(1 for c in range_calls if c["status"] == "Completed")
    missed_calls = sum(1 for c in range_calls if c["status"] in ("Missed", "Failed"))
    booked_calls = sum(1 for c in range_calls if c["outcome"] == "Appointment booked")
    avg_duration = (
        round(sum(c["durationSeconds"] for c in range_calls) / total_calls)
        if total_calls
        else 0
    )
    conversion_percent = round((booked_calls / total_calls) * 100, 1) if total_calls else 0.0

    buckets = _bucket_dates(days)
    step_days = 1 if days <= 7 else (5 if days <= 30 else (15 if days <= 90 else 30))
    volume = []
    for idx, (bucket_iso, label) in enumerate(buckets):
        bucket_end = datetime.fromisoformat(bucket_iso).date()
        bucket_start = bucket_end - timedelta(days=step_days - 1) if idx > 0 else bucket_end - timedelta(days=step_days - 1)
        matching = [
            c for c in range_calls
            if bucket_start <= c["_started_dt"].date() <= bucket_end
        ]
        volume.append({
            "label": label,
            "incoming": len(matching),
            "successful": sum(1 for c in matching if c["status"] == "Completed"),
            "missed": sum(1 for c in matching if c["status"] in ("Missed", "Failed")),
        })

    outcome_counts = defaultdict(int)
    for c in range_calls:
        outcome_counts[c["outcome"]] += 1

    outcomes = [
        {"name": name, "value": outcome_counts[name]}
        for name in (
            "Appointment booked",
            "General enquiry",
            "Call transferred",
            "Unresolved query",
        )
    ]

    last_activity = (
        all_calls[0]["_started_dt"].isoformat()
        if all_calls
        else None
    )

    public_calls = [
        {k: v for k, v in c.items() if k != "_started_dt"}
        for c in all_calls
    ]

    return {
        "range": range,
        "stats": {
            "totalCalls": total_calls,
            "successfulCalls": successful_calls,
            "missedCalls": missed_calls,
            "appointmentsBooked": booked_calls,
            "avgDurationSeconds": avg_duration,
            "conversionPercent": conversion_percent,
        },
        "volume": volume,
        "outcomes": outcomes,
        "status": {
            "online": bool(GROQ_API_KEY),
            "voiceConfigured": bool(SARVAM_API_KEY and GROQ_API_KEY),
            "ragConfigured": bool(QDRANT_ENABLED),
            "callsHandled": len(all_calls),
            "lastActivity": last_activity,
        },
        "calls": public_calls,
    }


@router.get("/reports")
def get_admin_reports(
    range: Literal["7d", "30d", "90d", "year"] = Query(default="30d"),
    current_admin: AuthenticatedUser = Depends(require_admin),
):
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Database connection unavailable")

    days = _range_days(range)
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    appointments = list(db["appointments"].find({}, {"_id": 0}))
    doctors = list(db["doctors"].find({}, {"_id": 0}))
    users_col = get_users_collection()
    patients = list(users_col.find({"role": "user"}, {"password_hash": 0})) if users_col is not None else []
    profiles_by_user = {
        p.get("user_id"): p
        for p in db["customer_profiles"].find({})
        if p.get("user_id")
    }
    doctor_map = {d["doctor_id"]: d for d in doctors if d.get("doctor_id")}

    all_calls = _build_call_records(db)
    range_calls = [c for c in all_calls if c["_started_dt"] >= cutoff]

    range_appointments = []
    for a in appointments:
        dt = _parse_iso_dt(a.get("appointment_start")) or _parse_iso_dt(a.get("created_at"))
        if dt and dt >= cutoff:
            range_appointments.append((a, dt))

    buckets = _bucket_dates(days)
    step_days = 1 if days <= 7 else (5 if days <= 30 else (15 if days <= 90 else 30))
    appt_series = []
    patient_trends = []
    ai_call_series = []

    for bucket_iso, label in buckets:
        b_end = datetime.fromisoformat(bucket_iso).date()
        b_start = b_end - timedelta(days=step_days - 1)
        b_appts = [a for a, dt in range_appointments if b_start <= dt.date() <= b_end]
        appt_series.append({
            "label": label,
            "total": len(b_appts),
            "completed": sum(1 for a in b_appts if a.get("status") == "completed"),
            "pending": sum(1 for a in b_appts if a.get("status") in ("scheduled", "pending")),
            "cancelled": sum(1 for a in b_appts if a.get("status") == "cancelled"),
        })

        new_count = 0
        existing_count = 0
        for p in patients:
            uid = str(p["_id"])
            prof = profiles_by_user.get(uid, {})
            reg_dt = _parse_iso_dt(prof.get("registration_date") or prof.get("created_at") or p.get("created_at"))
            if reg_dt:
                if b_start <= reg_dt.date() <= b_end:
                    new_count += 1
                elif reg_dt.date() < b_start:
                    existing_count += 1
            else:
                existing_count += 1
        patient_trends.append({
            "label": label,
            "newPatients": new_count,
            "existingPatients": existing_count,
        })

        b_calls = [c for c in range_calls if b_start <= c["_started_dt"].date() <= b_end]
        ai_call_series.append({
            "label": label,
            "calls": len(b_calls),
            "successful": sum(1 for c in b_calls if c["status"] == "Completed"),
            "missed": sum(1 for c in b_calls if c["status"] in ("Missed", "Failed")),
            "bookings": sum(1 for c in b_calls if c["outcome"] == "Appointment booked"),
        })

    dept_counts: dict[str, int] = defaultdict(int)
    for a, _ in range_appointments:
        doc_info = doctor_map.get(a.get("doctor_id"), {})
        dept = a.get("department") or doc_info.get("department") or doc_info.get("specialization") or "General"
        dept_counts[dept] += 1

    total_dept_appts = sum(dept_counts.values())
    departments = [
        {
            "department": dept,
            "appointments": count,
            "percentage": round((count / total_dept_appts) * 100, 1) if total_dept_appts else 0,
            "color": _DEPARTMENT_COLORS[idx % len(_DEPARTMENT_COLORS)],
        }
        for idx, (dept, count) in enumerate(sorted(dept_counts.items(), key=lambda x: x[1], reverse=True))
    ]

    gender_counts: dict[str, int] = defaultdict(int)
    age_counts = {"Child (0-17)": 0, "Adult (18-64)": 0, "Senior (65+)": 0}
    today = datetime.now(timezone.utc).date()
    for p in patients:
        prof = profiles_by_user.get(str(p["_id"]), {})
        gender = prof.get("gender") or "Unspecified"
        gender_counts[gender] += 1
        dob_str = prof.get("date_of_birth")
        if dob_str:
            try:
                dob = datetime.strptime(dob_str, "%Y-%m-%d").date()
                age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
                if age < 18:
                    age_counts["Child (0-17)"] += 1
                elif age >= 65:
                    age_counts["Senior (65+)"] += 1
                else:
                    age_counts["Adult (18-64)"] += 1
            except ValueError:
                age_counts["Adult (18-64)"] += 1
        else:
            age_counts["Adult (18-64)"] += 1

    gender_colors = {"Female": "#087E8B", "Male": "#14283F", "Non-binary": "#D3A54A", "Unspecified": "#94A3B8"}
    gender_distribution = [
        {"name": name, "value": count, "color": gender_colors.get(name, "#5C8D89")}
        for name, count in gender_counts.items()
        if count > 0
    ]
    age_colors = {"Child (0-17)": "#D3A54A", "Adult (18-64)": "#087E8B", "Senior (65+)": "#14283F"}
    age_distribution = [
        {"name": name, "value": count, "color": age_colors[name]}
        for name, count in age_counts.items()
        if count > 0
    ]

    doctor_perf = []
    for doc in doctors:
        did = doc.get("doctor_id", "")
        d_appts = [a for a in appointments if a.get("doctor_id") == did]
        total_d = len(d_appts)
        completed_d = sum(1 for a in d_appts if a.get("status") == "completed")
        cancelled_d = sum(1 for a in d_appts if a.get("status") == "cancelled")
        rate = round((completed_d / total_d) * 100, 1) if total_d else 0.0
        doctor_perf.append({
            "id": did,
            "name": doc.get("name", did),
            "department": doc.get("department") or doc.get("specialization") or "General",
            "totalAppointments": total_d,
            "completed": completed_d,
            "cancelled": cancelled_d,
            "completionRate": rate,
        })

    total_calls = len(range_calls)
    successful_calls = sum(1 for c in range_calls if c["status"] == "Completed")
    missed_calls = sum(1 for c in range_calls if c["status"] in ("Missed", "Failed"))
    booked_calls = sum(1 for c in range_calls if c["outcome"] == "Appointment booked")
    avg_duration = round(sum(c["durationSeconds"] for c in range_calls) / total_calls) if total_calls else 0
    conversion_percent = round((booked_calls / total_calls) * 100, 1) if total_calls else 0.0

    outcome_counts = defaultdict(int)
    for c in range_calls:
        outcome_counts[c["outcome"]] += 1
    ai_outcomes = [
        {"name": "Appointment booked", "value": outcome_counts["Appointment booked"], "color": "#087E8B"},
        {"name": "General enquiry", "value": outcome_counts["General enquiry"], "color": "#14283F"},
        {"name": "Call transferred", "value": outcome_counts["Call transferred"], "color": "#D3A54A"},
        {"name": "Unresolved query", "value": outcome_counts["Unresolved query"], "color": "#C65B62"},
    ]

    return {
        "range": range,
        "stats": {
            "totalAppointments": len(appointments),
            "totalPatients": len(patients),
            "totalDoctors": len(doctors),
            "aiCallsHandled": len(all_calls),
        },
        "appointments": appt_series,
        "departments": departments,
        "patientTrends": patient_trends,
        "genderDistribution": gender_distribution,
        "ageDistribution": age_distribution,
        "doctorPerformance": doctor_perf,
        "aiAnalytics": {
            "summary": {
                "callsHandled": total_calls,
                "successfulCalls": successful_calls,
                "missedCalls": missed_calls,
                "appointmentsBooked": booked_calls,
                "conversionPercent": conversion_percent,
                "avgDurationSeconds": avg_duration,
            },
            "aiCalls": ai_call_series,
            "aiOutcomes": ai_outcomes,
        },
    }


DEFAULT_HOSPITAL_SETTINGS = {
    "general": {
        "clinicName": "City Care Hospital",
        "contactEmail": "admin@citycare.example",
        "phoneNumber": "(555) 010-0100",
        "address": "2400 Willow Creek Road, Austin, TX 78701",
        "timeZone": "America/Chicago",
        "dateFormat": "MM/DD/YYYY",
    },
    "appointments": {
        "defaultDuration": 30,
        "bufferTime": 10,
        "bookingEnabled": True,
        "cancellationAllowed": True,
        "reschedulingAllowed": True,
    },
    "aiReceptionist": {
        "displayName": "Ava",
        "greeting": "Welcome to City Care Hospital. How can I help you today?",
        "language": "English",
        "enabled": True,
        "afterHoursMessage": "Our team is currently unavailable. Please call during regular business hours.",
    },
    "notifications": {
        "emailNotifications": True,
        "appointmentConfirmations": True,
        "appointmentReminders": True,
        "cancellationNotifications": True,
        "newPatientNotifications": False,
    },
    "appearance": {
        "theme": "light",
    },
}


class SettingsPayload(BaseModel):
    general: Optional[dict[str, Any]] = None
    appointments: Optional[dict[str, Any]] = None
    aiReceptionist: Optional[dict[str, Any]] = None
    notifications: Optional[dict[str, Any]] = None
    appearance: Optional[dict[str, Any]] = None


class AdminProfileUpdate(BaseModel):
    displayName: str = Field(min_length=2, max_length=100)
    email: EmailStr


class AdminPasswordChange(BaseModel):
    currentPassword: str = Field(min_length=1)
    newPassword: str = Field(min_length=8, max_length=128)


@router.get("/settings")
def get_admin_settings(current_admin: AuthenticatedUser = Depends(require_admin)):
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Database connection unavailable")
    stored = db["hospital_settings"].find_one({"_id": "default"}) or {}
    stored.pop("_id", None)
    merged = {
        key: {**DEFAULT_HOSPITAL_SETTINGS[key], **stored.get(key, {})}
        for key in DEFAULT_HOSPITAL_SETTINGS
    }
    return {
        **merged,
        "profile": {
            "displayName": current_admin.name,
            "email": current_admin.email,
            "role": "Administrator",
        },
    }


@router.put("/settings")
def update_admin_settings(
    payload: SettingsPayload,
    current_admin: AuthenticatedUser = Depends(require_admin),
):
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="Database connection unavailable")
    updates = payload.model_dump(exclude_unset=True)
    if updates:
        updates["updated_at"] = datetime.now(timezone.utc).isoformat()
        db["hospital_settings"].update_one(
            {"_id": "default"},
            {"$set": updates},
            upsert=True,
        )
    return get_admin_settings(current_admin)


@router.put("/profile")
async def update_admin_profile(
    payload: AdminProfileUpdate,
    current_admin: AuthenticatedUser = Depends(require_admin),
):
    users = get_users_collection()
    if users is None or not ObjectId.is_valid(current_admin.user_id):
        raise HTTPException(status_code=503, detail="Database connection unavailable")

    new_email = payload.email.strip().lower()
    new_name = payload.displayName.strip()
    existing = await asyncio.to_thread(
        users.find_one,
        {"email": new_email, "_id": {"$ne": ObjectId(current_admin.user_id)}},
    )
    if existing:
        raise HTTPException(status_code=409, detail="An account with this email already exists")

    await asyncio.to_thread(
        users.update_one,
        {"_id": ObjectId(current_admin.user_id)},
        {"$set": {"name": new_name, "email": new_email}},
    )
    remaining_ttl = await get_session_ttl(current_admin.session_id)
    await create_session(
        session_id=current_admin.session_id,
        user_id=current_admin.user_id,
        role=current_admin.role,
        email=new_email,
        name=new_name,
        ttl=remaining_ttl if remaining_ttl and remaining_ttl > 0 else SESSION_TTL,
    )
    return {
        "message": "Profile updated successfully",
        "user": {
            "id": current_admin.user_id,
            "name": new_name,
            "email": new_email,
            "role": current_admin.role,
        },
    }


@router.post("/change-password")
def change_admin_password(
    payload: AdminPasswordChange,
    current_admin: AuthenticatedUser = Depends(require_admin),
):
    users = get_users_collection()
    if users is None or not ObjectId.is_valid(current_admin.user_id):
        raise HTTPException(status_code=503, detail="Database connection unavailable")

    user_doc = users.find_one({"_id": ObjectId(current_admin.user_id)})
    if not user_doc or not verify_password(payload.currentPassword, user_doc.get("password_hash", "")):
        raise HTTPException(status_code=401, detail="Current password is incorrect")

    users.update_one(
        {"_id": ObjectId(current_admin.user_id)},
        {"$set": {"password_hash": hash_password(payload.newPassword)}},
    )
    return {"message": "Password changed successfully"}


class EmergencyContactItem(BaseModel):
    id: Optional[str] = None
    label: str = Field(min_length=2, max_length=100)
    department: str = Field(default="Emergency Care", min_length=2, max_length=100)
    phone: str = Field(min_length=3, max_length=30)
    priority: int = Field(ge=1, le=4)
    is_active: bool = True


class EmergencyContactsUpdatePayload(BaseModel):
    contacts: list[EmergencyContactItem] = Field(min_length=1, max_length=4)


@router.get("/emergency-contacts")
def get_admin_emergency_contacts(
    current_admin: AuthenticatedUser = Depends(require_admin),
):
    """Return all configured emergency contacts (active and inactive) for admin editing."""
    return {"contacts": get_emergency_contacts(include_inactive=True)}


@router.put("/emergency-contacts")
def update_admin_emergency_contacts(
    payload: EmergencyContactsUpdatePayload,
    current_admin: AuthenticatedUser = Depends(require_admin),
):
    """Validate 1-4 emergency contacts, persist to MongoDB, and invalidate 60s TTL cache."""
    try:
        saved = upsert_emergency_contacts(
            [item.model_dump() for item in payload.contacts],
            updated_by=current_admin.user_id,
        )
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    except RuntimeError as err:
        raise HTTPException(status_code=503, detail=str(err))

    return {
        "message": "Emergency contacts updated — AI Receptionist synced",
        "contacts": saved,
    }


@router.put("/hospital-info")
def update_admin_hospital_info(
    payload: dict[str, Any],
    business_id: Optional[str] = None,
    current_admin: AuthenticatedUser = Depends(require_admin),
):
    """Update structured Hospital Information directly in MongoDB and refresh AI cache."""
    from services.hospital_info import upsert_hospital_info

    try:
        saved = upsert_hospital_info(payload, business_id=business_id)
    except RuntimeError as err:
        raise HTTPException(status_code=503, detail=str(err))
    return {
        "message": "Hospital information updated — AI Receptionist synced",
        "hospital_info": saved,
    }


class KnowledgeGapStatusUpdate(BaseModel):
    status: Literal["open", "resolved"]


@router.get("/knowledge-gaps")
def get_admin_knowledge_gaps(
    status_filter: Optional[Literal["open", "resolved"]] = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    current_admin: AuthenticatedUser = Depends(require_admin),
):
    """Return unanswered caller questions aggregated from live AI turns."""
    from services.knowledge_gaps import list_knowledge_gaps

    return list_knowledge_gaps(status_filter=status_filter, limit=limit)


@router.patch("/knowledge-gaps/{gap_id}")
def patch_admin_knowledge_gap(
    gap_id: str,
    payload: KnowledgeGapStatusUpdate,
    current_admin: AuthenticatedUser = Depends(require_admin),
):
    """Mark a knowledge gap as resolved or re-open it."""
    from services.knowledge_gaps import update_knowledge_gap_status

    try:
        updated = update_knowledge_gap_status(gap_id, payload.status)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    except RuntimeError as err:
        raise HTTPException(status_code=503, detail=str(err))
    if updated is None:
        raise HTTPException(status_code=404, detail="Knowledge gap not found")
    return {"message": "Knowledge gap updated", "gap": updated}

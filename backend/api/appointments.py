"""Appointment management routes integrated with the existing Redis-session auth."""

from datetime import date, datetime, time, timedelta, timezone
from uuid import uuid4
from typing import Optional
from zoneinfo import ZoneInfo
import re

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError
from bson import ObjectId
from services.appointment_tools import get_doctor_availability

from database.mongodb import get_db, get_users_collection
from middleware.auth import (
    AuthenticatedUser,
    require_authenticated_user,
    require_admin,
)


router = APIRouter(
    prefix="/appointments",
    tags=["Appointment Management"],
)

SLOT_MINUTES = 30


# ============================================================
# REQUEST MODELS
# ============================================================

class AppointmentCreate(BaseModel):
    doctor_id: str = Field(
        min_length=1,
        max_length=100
    )

    service: str = Field(
        min_length=2,
        max_length=150
    )

    appointment_start: datetime

    reason: Optional[str] = Field(
        default=None,
        max_length=1000
    )

    user_id: Optional[str] = Field(
        default=None,
        max_length=100
    )

    department: Optional[str] = Field(
        default=None,
        max_length=150
    )


class AdminAppointmentUpdate(BaseModel):
    doctor_id: Optional[str] = Field(default=None, min_length=1, max_length=100)
    service: Optional[str] = Field(default=None, min_length=2, max_length=150)
    department: Optional[str] = Field(default=None, max_length=150)
    reason: Optional[str] = Field(default=None, max_length=1000)
    appointment_start: Optional[datetime] = None
    status: Optional[str] = Field(default=None, max_length=50)


class RescheduleRequest(BaseModel):
    new_start: datetime


# ============================================================
# DATABASE COLLECTIONS
# ============================================================

def collections():
    db = get_db()

    if db is None:
        raise HTTPException(
            status_code=503,
            detail="MongoDB connection unavailable"
        )

    return (
        db["appointments"],
        db["booking_slots"]
    )


# ============================================================
# DATE / TIME HELPERS
# ============================================================

def as_utc(value: datetime) -> datetime:
    """
    Validate appointment datetime and convert it to UTC.
    """

    # Timezone is required
    if value.tzinfo is None or value.utcoffset() is None:
        raise HTTPException(
            status_code=400,
            detail=(
                "Provide a timezone, e.g. "
                "2026-10-10T09:00:00+05:30"
            )
        )

    # Convert to UTC
    value = value.astimezone(timezone.utc)

    # Appointment must be on :00 or :30
    if (
        value.second != 0
        or value.microsecond != 0
        or value.minute not in (0, 30)
    ):
        raise HTTPException(
            status_code=400,
            detail=(
                "Appointments must start on a 30-minute "
                "boundary (:00 or :30)"
            )
        )

    # Appointment must be in the future
    if value <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=400,
            detail="Appointment must be in the future"
        )

    return value


def iso(value: datetime) -> str:
    """
    Convert datetime to UTC ISO format.
    """

    return value.astimezone(timezone.utc).isoformat()


INDIA_TZ = ZoneInfo("Asia/Kolkata")


def make_slot_id(
    doctor_id: str,
    start: datetime
) -> str:
    """
    Generate a unique slot ID using doctor + appointment time.
    """

    return f"{doctor_id}:{iso(start)}"


def make_patient_slot_id(
    user_id: str,
    start: datetime
) -> str:
    """
    Generate a unique slot ID using patient + appointment time
    to prevent a patient from booking two overlapping appointments.
    """

    return f"patient:{user_id}:{iso(start)}"


def make_patient_doctor_day_id(
    user_id: str,
    doctor_id: str,
    start: datetime
) -> str:
    """
    Generate a unique lock ID for patient + doctor + local IST date
    to prevent duplicate bookings with the same doctor on the same day.
    """

    local_day = start.astimezone(INDIA_TZ).date().isoformat()
    return f"patient_doc_day:{user_id}:{doctor_id}:{local_day}"


# ============================================================
# RESPONSE HELPER
# ============================================================

def public_appointment(doc: dict, doctor_map: Optional[dict] = None) -> dict:
    """
    Remove MongoDB's internal ObjectId before returning
    the document through FastAPI.
    """
    cleaned = {
        key: value
        for key, value in doc.items()
        if key != "_id"
    }
    if doctor_map is not None:
        doctor = doctor_map.get(cleaned.get("doctor_id"))
        if doctor:
            if not cleaned.get("doctor_name"):
                cleaned["doctor_name"] = doctor.get("name")
            if not cleaned.get("department"):
                cleaned["department"] = doctor.get("department") or doctor.get("specialization")
    return cleaned


def _doctor_lookup_map() -> dict[str, dict]:
    db = get_db()
    if db is None:
        return {}
    return {
        doc["doctor_id"]: doc
        for doc in db["doctors"].find({}, {"_id": 0, "doctor_id": 1, "name": 1, "department": 1, "specialization": 1})
        if doc.get("doctor_id")
    }


# ============================================================
# APPOINTMENT LOOKUP
# ============================================================

def find_appointment_or_404(
    appointments,
    appointment_id: str
):
    """
    Find appointment by appointment_id.
    """

    doc = appointments.find_one(
        {
            "appointment_id": appointment_id
        }
    )

    if not doc:
        raise HTTPException(
            status_code=404,
            detail="Appointment not found"
        )

    return doc


def get_scheduled_appointments(user_id: str):
    """
    Retrieve upcoming scheduled appointments
    belonging to a specific patient.
    """
    appointments, _ = collections()
    now = iso(
        datetime.now(timezone.utc)
    )
    docs = (
        appointments
        .find({
            "user_id": user_id,
            "status": "scheduled",
            "appointment_start": {
                "$gte": now
            }
        })
        .sort(
            "appointment_start",
            1
        )
    )
    return [
        public_appointment(doc)
        for doc in docs
    ]


# ============================================================
# AUTHORIZATION
# ============================================================

def ensure_owner_or_admin(
    doc: dict,
    current_user: AuthenticatedUser
):
    """
    Allow appointment access only to:
    - appointment owner
    - admin
    """

    if (
        current_user.role != "admin"
        and doc.get("user_id") != current_user.user_id
    ):
        raise HTTPException(
            status_code=403,
            detail=(
                "You cannot access another customer's "
                "appointment"
            )
        )


# ============================================================
# CHECK AVAILABLE APPOINTMENT SLOTS
# ============================================================

@router.get("/availability")
def availability(
    doctor_id: str = Query(
        min_length=1
    ),

    appointment_date: date = Query(
        description=(
            "Date in the timezone represented "
            "by timezone_offset"
        )
    ),

    timezone_offset: str = Query(
        default="+05:30",
        description=(
            "UTC offset such as +05:30"
        )
    ),

    current_user: AuthenticatedUser = Depends(
        require_authenticated_user
    ),
):
    return get_doctor_availability(
        doctor_id=doctor_id,
        appointment_date=appointment_date,
        timezone_offset=timezone_offset
    )


# ============================================================
# BOOK APPOINTMENT
# ============================================================

def create_appointment_record(
    payload: AppointmentCreate,
    user_id: str,
    customer_name: str,
    customer_email: str,
):
    """Create an appointment and reserve its time slot."""

    # 1. Validate appointment time
    start = as_utc(payload.appointment_start)

    # 2. Get MongoDB collections
    appointments, slots_collection = collections()

    # 2b. Verify doctor exists and is available
    db = get_db()
    if db is not None:
        doctor_doc = db["doctors"].find_one({"doctor_id": payload.doctor_id})
        if doctor_doc is None:
            raise HTTPException(
                status_code=404,
                detail="Selected doctor not found",
            )
        if not doctor_doc.get("available", True):
            raise HTTPException(
                status_code=400,
                detail="Selected doctor is currently unavailable",
            )

    # 3. Verify authenticated user exists
    users = get_users_collection()
    user_doc = (
        users.find_one(
            {"_id": ObjectId(user_id)}
        )
        if (
            users is not None
            and ObjectId.is_valid(user_id)
        )
        else None
    )

    if not user_doc:
        raise HTTPException(
            status_code=401,
            detail="Authenticated account was not found"
        )

    # 4. Generate atomic lock keys (patient+time, patient+doctor+day, doctor+time)
    slot_key = make_slot_id(payload.doctor_id, start)
    patient_slot_key = make_patient_slot_id(user_id, start)
    patient_doc_day_key = make_patient_doctor_day_id(user_id, payload.doctor_id, start)

    # 5a. Prevent the same patient from double-booking the same time slot
    try:
        slots_collection.insert_one(
            {
                "_id": patient_slot_key,
                "kind": "patient_slot",
                "user_id": user_id,
                "doctor_id": payload.doctor_id,
                "appointment_start": iso(start),
            }
        )
    except DuplicateKeyError:
        raise HTTPException(
            status_code=409,
            detail="You already have an appointment scheduled at this time",
        )

    # 5b. Prevent the same patient from booking the same doctor twice on the same day
    try:
        slots_collection.insert_one(
            {
                "_id": patient_doc_day_key,
                "kind": "patient_doctor_day",
                "user_id": user_id,
                "doctor_id": payload.doctor_id,
                "appointment_start": iso(start),
            }
        )
    except DuplicateKeyError:
        slots_collection.delete_one({"_id": patient_slot_key})
        raise HTTPException(
            status_code=409,
            detail="You already have an appointment booked with this doctor on this date. Please reschedule your existing appointment instead.",
        )

    # 5c. Reserve atomic doctor/time slot (prevents two patients booking same slot)
    try:
        slots_collection.insert_one(
            {
                "_id": slot_key,
                "kind": "doctor_slot",
                "user_id": user_id,
                "doctor_id": payload.doctor_id,
                "appointment_start": iso(start),
            }
        )
    except DuplicateKeyError:
        slots_collection.delete_many(
            {"_id": {"$in": [patient_slot_key, patient_doc_day_key]}}
        )
        raise HTTPException(
            status_code=409,
            detail="This doctor is already booked at that time",
        )

    # 6. Generate appointment ID & enrich doctor metadata
    appointment_id = str(uuid4())
    db = get_db()
    doctor_doc = db["doctors"].find_one({"doctor_id": payload.doctor_id}) if db is not None else None
    doctor_name = doctor_doc.get("name") if doctor_doc else None
    department = (
        payload.department
        or (doctor_doc.get("department") if doctor_doc else None)
        or (doctor_doc.get("specialization") if doctor_doc else None)
    )

    # 7. Create appointment document
    doc = {
        "appointment_id": appointment_id,
        "user_id": user_id,
        "customer_name": customer_name,
        "customer_email": customer_email,
        "doctor_id": payload.doctor_id,
        "doctor_name": doctor_name,
        "department": department,
        "service": payload.service,
        "reason": payload.reason,
        "appointment_start": iso(start),
        "appointment_end": iso(
            start + timedelta(minutes=SLOT_MINUTES)
        ),
        "status": "scheduled",
        "created_at": iso(datetime.now(timezone.utc)),
        "updated_at": None,
    }

    # 8. Save appointment
    try:
        appointments.insert_one(doc)
    except Exception:
        slots_collection.delete_many(
            {"_id": {"$in": [slot_key, patient_slot_key, patient_doc_day_key]}}
        )
        raise HTTPException(
            status_code=500,
            detail="Could not save appointment; please retry"
        )

    # 9. Return appointment
    return public_appointment(doc)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED
)
def book_appointment(
    payload: AppointmentCreate,
    current_user: AuthenticatedUser = Depends(
        require_authenticated_user
    ),
):
    """
    Swagger/API endpoint.
    Uses the shared booking function.
    """
    target_user_id = current_user.user_id
    target_name = current_user.name
    target_email = current_user.email

    if current_user.role == "admin" and payload.user_id:
        users = get_users_collection()
        patient_doc = (
            users.find_one({"_id": ObjectId(payload.user_id)})
            if users is not None and ObjectId.is_valid(payload.user_id)
            else None
        )
        if not patient_doc:
            raise HTTPException(
                status_code=404,
                detail="Selected patient account was not found"
            )
        target_user_id = str(patient_doc["_id"])
        target_name = patient_doc.get("name", "")
        target_email = patient_doc.get("email", "")

    return create_appointment_record(
        payload=payload,
        user_id=target_user_id,
        customer_name=target_name,
        customer_email=target_email,
    )


# ============================================================
# GET CURRENT USER'S APPOINTMENTS
# ============================================================

@router.get("/my")
def my_appointments(
    current_user: AuthenticatedUser = Depends(
        require_authenticated_user
    )
):
    """
    Return all appointments belonging
    to the currently authenticated user.
    """

    appointments, _ = collections()

    docs = (
        appointments
        .find(
            {
                "user_id": current_user.user_id
            }
        )
        .sort(
            "appointment_start",
            -1
        )
    )

    doctor_map = _doctor_lookup_map()
    return {
        "appointments": [
            public_appointment(doc, doctor_map)
            for doc in docs
        ]
    }


# ============================================================
# ADMIN - GET ALL APPOINTMENTS
# ============================================================

@router.get("")
def list_all_appointments(
    current_admin: AuthenticatedUser = Depends(
        require_admin
    )
):
    """
    Admin-only endpoint to retrieve
    all appointments.
    """

    appointments, _ = collections()
    doctor_map = _doctor_lookup_map()

    docs = (
        appointments
        .find()
        .sort(
            "appointment_start",
            -1
        )
    )

    return {
        "appointments": [
            public_appointment(doc, doctor_map)
            for doc in docs
        ]
    }


# ============================================================
# GET SINGLE APPOINTMENT
# ============================================================

@router.get(
    "/{appointment_id}"
)
def get_appointment(
    appointment_id: str,

    current_user: AuthenticatedUser = Depends(
        require_authenticated_user
    ),
):
    """
    Get a single appointment.

    Allowed:
    - Appointment owner
    - Admin
    """

    appointments, _ = collections()

    doc = find_appointment_or_404(
        appointments,
        appointment_id
    )

    ensure_owner_or_admin(
        doc,
        current_user
    )

    return public_appointment(doc)


# ============================================================
# GET APPOINTMENT STATUS
# ============================================================

@router.get(
    "/{appointment_id}/status"
)
def appointment_status(
    appointment_id: str,

    current_user: AuthenticatedUser = Depends(
        require_authenticated_user
    ),
):
    """
    Return appointment status.
    """

    appointments, _ = collections()

    doc = find_appointment_or_404(
        appointments,
        appointment_id
    )

    ensure_owner_or_admin(
        doc,
        current_user
    )

    return {
        "appointment_id": appointment_id,
        "status": doc["status"],
        "appointment_start": doc[
            "appointment_start"
        ]
    }


# ============================================================
# CANCEL APPOINTMENT
# ============================================================

def cancel_appointment_record(
    appointment_id: str,
    user_id: str,
    role: str
):
    """Shared cancellation function for REST and voice booking."""

    appointments, slots_collection = collections()

    # 1. Find appointment
    doc = find_appointment_or_404(
        appointments,
        appointment_id
    )

    # 2. Check owner/admin authorization
    if (
        role != "admin"
        and doc.get("user_id") != user_id
    ):
        raise HTTPException(
            status_code=403,
            detail=(
                "You cannot cancel another customer's "
                "appointment"
            )
        )

    # 3. Only scheduled appointments can be cancelled
    if doc.get("status") != "scheduled":
        raise HTTPException(
            status_code=409,
            detail=(
                "Only scheduled appointments "
                "can be cancelled"
            )
        )

    now = iso(
        datetime.now(timezone.utc)
    )

    # 4. Update appointment
    result = appointments.update_one(
        {
            "appointment_id": appointment_id,
            "status": "scheduled"
        },
        {
            "$set": {
                "status": "cancelled",
                "updated_at": now,
                "cancelled_at": now
            }
        }
    )

    if result.modified_count != 1:
        raise HTTPException(
            status_code=409,
            detail=(
                "Appointment status changed; "
                "refresh and try again"
            )
        )

    # 5. Release doctor, patient-time, and patient-doctor-day locks
    old_start = datetime.fromisoformat(
        doc["appointment_start"]
    ).astimezone(timezone.utc)
    owner_id = str(doc.get("user_id") or user_id)

    slots_collection.delete_many(
        {
            "_id": {
                "$in": [
                    make_slot_id(doc["doctor_id"], old_start),
                    make_patient_slot_id(owner_id, old_start),
                    make_patient_doctor_day_id(owner_id, doc["doctor_id"], old_start),
                ]
            }
        }
    )

    return {
        "message": "Appointment cancelled",
        "appointment_id": appointment_id,
        "status": "cancelled"
    }


@router.patch(
    "/{appointment_id}/cancel"
)
def cancel_appointment(
    appointment_id: str,

    current_user: AuthenticatedUser = Depends(
        require_authenticated_user
    ),
):
    """
    Cancel a scheduled appointment.
    """
    return cancel_appointment_record(
        appointment_id=appointment_id,
        user_id=current_user.user_id,
        role=current_user.role
    )


# ============================================================
# RESCHEDULE APPOINTMENT
# ============================================================

def reschedule_appointment_record(
    appointment_id: str,
    new_start: datetime,
    user_id: str,
    role: str
):
    """
    Shared rescheduling function for REST API and voice agent.
    """

    # 1. Validate new appointment time
    new_start = as_utc(new_start)

    # 2. Get MongoDB collections
    appointments, slots_collection = collections()

    # 3. Find existing appointment
    doc = find_appointment_or_404(
        appointments,
        appointment_id
    )

    # 4. Check owner/admin authorization
    if (
        role != "admin"
        and doc.get("user_id") != user_id
    ):
        raise HTTPException(
            status_code=403,
            detail=(
                "You cannot reschedule another customer's "
                "appointment"
            )
        )

    # 5. Only scheduled appointments can be rescheduled
    if doc.get("status") != "scheduled":
        raise HTTPException(
            status_code=409,
            detail=(
                "Only scheduled appointments "
                "can be rescheduled"
            )
        )

    # 6. Get the old appointment time
    old_start = datetime.fromisoformat(
        doc["appointment_start"]
    ).astimezone(timezone.utc)

    # 7. Prevent rescheduling to the same time
    if new_start == old_start:
        raise HTTPException(
            status_code=400,
            detail="Choose a different appointment time"
        )

    # 8. Generate old and new lock keys (doctor+time, patient+time, patient+doctor+day)
    owner_id = str(doc.get("user_id") or user_id)
    new_key = make_slot_id(doc["doctor_id"], new_start)
    old_key = make_slot_id(doc["doctor_id"], old_start)
    new_patient_key = make_patient_slot_id(owner_id, new_start)
    old_patient_key = make_patient_slot_id(owner_id, old_start)
    new_pdd_key = make_patient_doctor_day_id(owner_id, doc["doctor_id"], new_start)
    old_pdd_key = make_patient_doctor_day_id(owner_id, doc["doctor_id"], old_start)

    acquired_new_keys: list[str] = []

    # 9a. Reserve patient+time lock (prevents rescheduling onto another appointment at same time)
    try:
        slots_collection.insert_one(
            {
                "_id": new_patient_key,
                "kind": "patient_slot",
                "user_id": owner_id,
                "doctor_id": doc["doctor_id"],
                "appointment_start": iso(new_start),
            }
        )
        acquired_new_keys.append(new_patient_key)
    except DuplicateKeyError:
        raise HTTPException(
            status_code=409,
            detail="You already have another appointment scheduled at this time",
        )

    # 9b. Reserve patient+doctor+day lock if moving to a different date
    if new_pdd_key != old_pdd_key:
        try:
            slots_collection.insert_one(
                {
                    "_id": new_pdd_key,
                    "kind": "patient_doctor_day",
                    "user_id": owner_id,
                    "doctor_id": doc["doctor_id"],
                    "appointment_start": iso(new_start),
                }
            )
            acquired_new_keys.append(new_pdd_key)
        except DuplicateKeyError:
            slots_collection.delete_many({"_id": {"$in": acquired_new_keys}})
            raise HTTPException(
                status_code=409,
                detail="You already have an appointment booked with this doctor on that date",
            )

    # 9c. Reserve the new doctor/time slot
    try:
        slots_collection.insert_one(
            {
                "_id": new_key,
                "kind": "doctor_slot",
                "user_id": owner_id,
                "doctor_id": doc["doctor_id"],
                "appointment_start": iso(new_start),
            }
        )
        acquired_new_keys.append(new_key)
    except DuplicateKeyError:
        slots_collection.delete_many({"_id": {"$in": acquired_new_keys}})
        raise HTTPException(
            status_code=409,
            detail="The requested time is already booked",
        )

    # 10. Update the appointment
    now = iso(datetime.now(timezone.utc))
    result = appointments.update_one(
        {
            "appointment_id": appointment_id,
            "status": "scheduled",
            "appointment_start": doc["appointment_start"]
        },
        {
            "$set": {
                "appointment_start": iso(new_start),
                "appointment_end": iso(
                    new_start + timedelta(minutes=SLOT_MINUTES)
                ),
                "updated_at": now
            }
        }
    )

    # 11. Release newly acquired locks if the update failed
    if result.modified_count != 1:
        slots_collection.delete_many({"_id": {"$in": acquired_new_keys}})
        raise HTTPException(
            status_code=409,
            detail="Appointment changed; refresh and try again"
        )

    # 12. Release old locks
    old_keys_to_release = [old_key, old_patient_key]
    if old_pdd_key != new_pdd_key:
        old_keys_to_release.append(old_pdd_key)
    slots_collection.delete_many({"_id": {"$in": old_keys_to_release}})

    # 13. Return the rescheduled appointment
    return {
        "message": "Appointment rescheduled",
        "appointment_id": appointment_id,
        "appointment_start": iso(new_start),
        "status": "scheduled"
    }


@router.patch(
    "/{appointment_id}/reschedule"
)
def reschedule_appointment(
    appointment_id: str,
    payload: RescheduleRequest,
    current_user: AuthenticatedUser = Depends(
        require_authenticated_user
    ),
):
    """
    Reschedule an existing appointment.
    """

    return reschedule_appointment_record(
        appointment_id=appointment_id,
        new_start=payload.new_start,
        user_id=current_user.user_id,
        role=current_user.role
    )


# ============================================================
# ADMIN - UPDATE APPOINTMENT
# ============================================================

@router.patch("/{appointment_id}")
def admin_update_appointment(
    appointment_id: str,
    payload: AdminAppointmentUpdate,
    current_admin: AuthenticatedUser = Depends(require_admin),
):
    """Admin-only endpoint to update appointment fields, doctor, time, or status."""
    appointments, slots_collection = collections()
    doc = find_appointment_or_404(appointments, appointment_id)

    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        return public_appointment(doc, _doctor_lookup_map())

    allowed_statuses = {"scheduled", "pending", "completed", "cancelled"}
    new_status = changes.get("status", doc.get("status", "scheduled"))
    if new_status not in allowed_statuses:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status '{new_status}'. Allowed: {', '.join(sorted(allowed_statuses))}",
        )

    old_doctor_id = doc["doctor_id"]
    new_doctor_id = changes.get("doctor_id", old_doctor_id)
    old_start = datetime.fromisoformat(doc["appointment_start"]).astimezone(timezone.utc)
    if "appointment_start" in changes and changes["appointment_start"] is not None:
        new_start = as_utc(changes["appointment_start"])
    else:
        new_start = old_start

    owner_id = str(doc.get("user_id") or "")
    old_key = make_slot_id(old_doctor_id, old_start)
    new_key = make_slot_id(new_doctor_id, new_start)
    old_patient_key = make_patient_slot_id(owner_id, old_start) if owner_id else None
    new_patient_key = make_patient_slot_id(owner_id, new_start) if owner_id else None
    old_pdd_key = make_patient_doctor_day_id(owner_id, old_doctor_id, old_start) if owner_id else None
    new_pdd_key = make_patient_doctor_day_id(owner_id, new_doctor_id, new_start) if owner_id else None

    slot_changed = old_key != new_key
    patient_slot_changed = old_patient_key != new_patient_key
    pdd_changed = old_pdd_key != new_pdd_key
    was_active = doc.get("status") != "cancelled"
    will_be_active = new_status != "cancelled"

    acquired_keys: list[str] = []
    if will_be_active:
        try:
            if new_patient_key and (patient_slot_changed or not was_active):
                slots_collection.insert_one(
                    {
                        "_id": new_patient_key,
                        "kind": "patient_slot",
                        "user_id": owner_id,
                        "doctor_id": new_doctor_id,
                        "appointment_start": iso(new_start),
                    }
                )
                acquired_keys.append(new_patient_key)
            if new_pdd_key and (pdd_changed or not was_active):
                slots_collection.insert_one(
                    {
                        "_id": new_pdd_key,
                        "kind": "patient_doctor_day",
                        "user_id": owner_id,
                        "doctor_id": new_doctor_id,
                        "appointment_start": iso(new_start),
                    }
                )
                acquired_keys.append(new_pdd_key)
            if slot_changed or not was_active:
                slots_collection.insert_one(
                    {
                        "_id": new_key,
                        "kind": "doctor_slot",
                        "user_id": owner_id,
                        "doctor_id": new_doctor_id,
                        "appointment_start": iso(new_start),
                    }
                )
                acquired_keys.append(new_key)
        except DuplicateKeyError:
            if acquired_keys:
                slots_collection.delete_many({"_id": {"$in": acquired_keys}})
            raise HTTPException(
                status_code=409,
                detail="This slot conflicts with an existing appointment for the doctor or patient",
            )

    updates: dict = {
        "updated_at": iso(datetime.now(timezone.utc)),
    }
    if "doctor_id" in changes:
        updates["doctor_id"] = new_doctor_id
        db = get_db()
        doctor_doc = db["doctors"].find_one({"doctor_id": new_doctor_id}) if db is not None else None
        if doctor_doc:
            updates["doctor_name"] = doctor_doc.get("name")
            if "department" not in changes:
                updates["department"] = doctor_doc.get("department") or doctor_doc.get("specialization")
    if "department" in changes:
        updates["department"] = changes["department"]
    if "service" in changes:
        updates["service"] = changes["service"]
    if "reason" in changes:
        updates["reason"] = changes["reason"]
    if "appointment_start" in changes and changes["appointment_start"] is not None:
        updates["appointment_start"] = iso(new_start)
        updates["appointment_end"] = iso(new_start + timedelta(minutes=SLOT_MINUTES))
    if "status" in changes:
        updates["status"] = new_status
        if new_status == "cancelled":
            updates["cancelled_at"] = updates["updated_at"]

    result = appointments.update_one(
        {"appointment_id": appointment_id},
        {"$set": updates},
    )
    if result.matched_count == 0:
        if acquired_keys:
            slots_collection.delete_many({"_id": {"$in": acquired_keys}})
        raise HTTPException(status_code=404, detail="Appointment not found")

    if was_active:
        old_to_release: list[str] = []
        if not will_be_active or slot_changed:
            old_to_release.append(old_key)
        if old_patient_key and (not will_be_active or patient_slot_changed):
            old_to_release.append(old_patient_key)
        if old_pdd_key and (not will_be_active or pdd_changed):
            old_to_release.append(old_pdd_key)
        if old_to_release:
            slots_collection.delete_many({"_id": {"$in": old_to_release}})

    updated_doc = find_appointment_or_404(appointments, appointment_id)
    return public_appointment(updated_doc, _doctor_lookup_map())
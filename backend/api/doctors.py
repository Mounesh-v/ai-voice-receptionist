
import re
from datetime import datetime, timezone
from uuid import uuid4
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from database.mongodb import get_db
from middleware.auth import (
    AuthenticatedUser,
    require_authenticated_user,
    require_admin
)
from services.booking_suggestions import invalidate_doctor_cache
from services.stt_normalization import refresh_hospital_keyterms

router = APIRouter(
    prefix="/doctors",
    tags=["Doctor Management"]
)


# Request models
class DoctorCreate(BaseModel):
    id: Optional[str] = None
    doctor_id: Optional[str] = None
    name: str = Field(min_length=2, max_length=100)
    email: Optional[str] = None
    phone: Optional[str] = None
    department: Optional[str] = None
    specialization: str = Field(min_length=2, max_length=100)
    qualification: Optional[str] = None
    experience: Optional[int] = Field(default=None, ge=0)
    consultation_fee: Optional[float] = Field(default=None, ge=0)
    availability: Optional[str] = None
    available: bool = True
    location: Optional[str] = None
    languages: Optional[list[str]] = None
    bio: Optional[str] = None
    photo_url: Optional[str] = None
    schedule: Optional[dict[str, Any]] = None


class DoctorUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    email: Optional[str] = None
    phone: Optional[str] = None
    department: Optional[str] = None
    specialization: Optional[str] = Field(default=None, min_length=2, max_length=100)
    qualification: Optional[str] = None
    experience: Optional[int] = Field(default=None, ge=0)
    consultation_fee: Optional[float] = Field(default=None, ge=0)
    availability: Optional[str] = None
    available: Optional[bool] = None
    location: Optional[str] = None
    languages: Optional[list[str]] = None
    bio: Optional[str] = None
    photo_url: Optional[str] = None
    schedule: Optional[dict[str, Any]] = None


# Database helper
def get_doctors_collection():
    db = get_db()

    if db is None:
        raise HTTPException(
            status_code=503,
            detail="MongoDB connection unavailable"
        )

    return db["doctors"]


# Add doctor - Admin only
@router.post("", status_code=201)
def create_doctor(
    payload: DoctorCreate,
    admin: AuthenticatedUser = Depends(require_admin)
):
    doctors = get_doctors_collection()

    doctor = payload.model_dump(exclude_none=True)
    requested_id = (doctor.pop("id", None) or doctor.pop("doctor_id", None) or "").strip()
    if requested_id:
        if doctors.find_one({"doctor_id": requested_id}):
            raise HTTPException(
                status_code=409,
                detail=f"Doctor ID '{requested_id}' already exists"
            )
        doctor["doctor_id"] = requested_id
    else:
        doctor["doctor_id"] = str(uuid4())

    if "availability" in doctor:
        doctor["available"] = doctor["availability"] == "Available"
    else:
        doctor["availability"] = "Available" if doctor.get("available", True) else "Unavailable"

    if not doctor.get("department"):
        doctor["department"] = doctor.get("specialization")

    doctor["created_at"] = datetime.now(
        timezone.utc
    ).isoformat()

    doctors.insert_one(doctor)
    invalidate_doctor_cache()
    refresh_hospital_keyterms()

    doctor.pop("_id", None)

    return {
        "message": "Doctor added successfully",
        "doctor": doctor
    }


# Get all doctors
@router.get("")
def list_doctors(
    specialization: Optional[str] = None,
    include_unavailable: bool = False,
    current_user: AuthenticatedUser = Depends(
        require_authenticated_user
    )
):
    doctors = get_doctors_collection()

    query: dict[str, Any] = {}
    if not (include_unavailable and current_user.role == "admin"):
        query["available"] = True

    if specialization:
        query["specialization"] = {
            "$regex": f"^{re.escape(specialization.strip())}$",
            "$options": "i"
        }

    result = []

    for doctor in doctors.find(query):
        doctor.pop("_id", None)
        result.append(doctor)

    return {"doctors": result}


# Get doctor by ID
@router.get("/{doctor_id}")
def get_doctor(
    doctor_id: str,
    current_user: AuthenticatedUser = Depends(
        require_authenticated_user
    )
):
    doctors = get_doctors_collection()

    query: dict[str, Any] = {"doctor_id": doctor_id}
    if current_user.role != "admin":
        query["available"] = True

    doctor = doctors.find_one(query)

    if not doctor:
        raise HTTPException(
            status_code=404,
            detail="Doctor not found"
        )

    doctor.pop("_id", None)

    return {"doctor": doctor}


# Update doctor - Admin only
@router.patch("/{doctor_id}")
def update_doctor(
    doctor_id: str,
    payload: DoctorUpdate,
    admin: AuthenticatedUser = Depends(require_admin)
):
    doctors = get_doctors_collection()
    existing = doctors.find_one({"doctor_id": doctor_id})
    if not existing:
        raise HTTPException(
            status_code=404,
            detail="Doctor not found"
        )

    changes = payload.model_dump(exclude_unset=True)
    if "availability" in changes and changes["availability"] is not None:
        changes["available"] = changes["availability"] == "Available"
    elif "available" in changes and changes["available"] is not None:
        changes["availability"] = "Available" if changes["available"] else "Unavailable"

    if changes:
        changes["updated_at"] = datetime.now(timezone.utc).isoformat()
        doctors.update_one({"doctor_id": doctor_id}, {"$set": changes})
        existing.update(changes)
        invalidate_doctor_cache()
        refresh_hospital_keyterms()

    existing.pop("_id", None)
    return {
        "message": "Doctor updated successfully",
        "doctor": existing
    }


# Delete doctor - Admin only
@router.delete("/{doctor_id}")
def delete_doctor(
    doctor_id: str,
    admin: AuthenticatedUser = Depends(require_admin)
):
    doctors = get_doctors_collection()
    result = doctors.delete_one({"doctor_id": doctor_id})
    if result.deleted_count == 0:
        raise HTTPException(
            status_code=404,
            detail="Doctor not found"
        )

    invalidate_doctor_cache()
    refresh_hospital_keyterms()

    return {
        "message": "Doctor removed successfully",
        "doctor_id": doctor_id
    }

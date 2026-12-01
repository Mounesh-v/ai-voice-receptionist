"""Customer profile and appointment history routes."""
from datetime import datetime, timezone
import secrets
from typing import Any, Literal, Optional, Union

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from database.mongodb import get_db, get_users_collection
from middleware.auth import AuthenticatedUser, require_authenticated_user, require_admin
from models.user import UserRole
from services.security import hash_password

router = APIRouter(prefix="/customers", tags=["Customer Management"])


class EmergencyContactPayload(BaseModel):
    name: Optional[str] = Field(default="", max_length=100)
    relationship: Optional[str] = Field(default="", max_length=100)
    phone: Optional[str] = Field(default="", max_length=30)


class CustomerProfileUpdate(BaseModel):
    phone: Optional[str] = Field(default=None, min_length=7, max_length=20)
    address: Optional[str] = Field(default=None, max_length=300)
    date_of_birth: Optional[str] = Field(default=None, description="YYYY-MM-DD")
    emergency_contact: Optional[Union[str, EmergencyContactPayload]] = None


class AdminCustomerCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: Optional[str] = Field(default=None, min_length=6, max_length=128)
    gender: Optional[str] = "Female"
    date_of_birth: Optional[str] = None
    blood_group: Optional[str] = "O+"
    phone: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    registration_date: Optional[str] = None
    status: Optional[Literal["Active", "Inactive"]] = "Active"
    medical_conditions: Optional[list[str]] = None
    allergies: Optional[list[str]] = None
    medications: Optional[list[str]] = None
    emergency_contact: Optional[Union[str, EmergencyContactPayload]] = None


class AdminCustomerUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    email: Optional[EmailStr] = None
    gender: Optional[str] = None
    date_of_birth: Optional[str] = None
    blood_group: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    registration_date: Optional[str] = None
    status: Optional[Literal["Active", "Inactive"]] = None
    medical_conditions: Optional[list[str]] = None
    allergies: Optional[list[str]] = None
    medications: Optional[list[str]] = None
    emergency_contact: Optional[Union[str, EmergencyContactPayload]] = None


class CustomerStatusUpdate(BaseModel):
    status: Literal["Active", "Inactive"]


def db_or_503():
    db = get_db()
    if db is None:
        raise HTTPException(status_code=503, detail="MongoDB connection unavailable")
    return db


def customer_public(doc: dict) -> dict:
    doc.pop("_id", None)
    return doc


def _build_customer_record(user_doc: dict, profile: Optional[dict]) -> dict[str, Any]:
    prof = dict(profile or {})
    prof.pop("_id", None)
    user_id = str(user_doc["_id"])
    created_at = prof.get("created_at") or user_doc.get("created_at")
    if isinstance(created_at, datetime):
        created_at = created_at.isoformat()
    reg_date = prof.get("registration_date") or (
        str(created_at)[:10] if created_at else None
    )
    return {
        "user_id": user_id,
        "name": user_doc.get("name", ""),
        "email": user_doc.get("email", ""),
        "role": user_doc.get("role", "user"),
        "phone": prof.get("phone"),
        "address": prof.get("address"),
        "city": prof.get("city"),
        "gender": prof.get("gender"),
        "date_of_birth": prof.get("date_of_birth"),
        "blood_group": prof.get("blood_group"),
        "status": prof.get("status", "Active"),
        "medical_conditions": prof.get("medical_conditions", []),
        "allergies": prof.get("allergies", []),
        "medications": prof.get("medications", []),
        "emergency_contact": prof.get("emergency_contact"),
        "registration_date": reg_date,
        "created_at": created_at,
    }


@router.get("/me")
def get_my_customer_profile(current_user: AuthenticatedUser = Depends(require_authenticated_user)):
    db = db_or_503()
    users = get_users_collection()
    user_doc = users.find_one({"_id": ObjectId(current_user.user_id)}) if users is not None and ObjectId.is_valid(current_user.user_id) else None
    if not user_doc:
        raise HTTPException(status_code=404, detail="User account not found")
    profile = db["customer_profiles"].find_one({"user_id": current_user.user_id}) or {}
    profile.pop("_id", None)
    return {
        "user_id": current_user.user_id,
        "name": user_doc.get("name", current_user.name),
        "email": user_doc.get("email", current_user.email),
        "role": current_user.role,
        "phone": profile.get("phone"),
        "address": profile.get("address"),
        "date_of_birth": profile.get("date_of_birth"),
        "emergency_contact": profile.get("emergency_contact"),
    }


@router.put("/me")
def update_my_customer_profile(
    payload: CustomerProfileUpdate,
    current_user: AuthenticatedUser = Depends(require_authenticated_user),
):
    db = db_or_503()
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="Provide at least one profile field")
    if "date_of_birth" in changes and changes["date_of_birth"]:
        try:
            datetime.strptime(changes["date_of_birth"], "%Y-%m-%d")
        except ValueError:
            raise HTTPException(status_code=400, detail="date_of_birth must use YYYY-MM-DD")
    changes["updated_at"] = datetime.now(timezone.utc).isoformat()
    db["customer_profiles"].update_one(
        {"user_id": current_user.user_id},
        {"$set": {**changes, "user_id": current_user.user_id}, "$setOnInsert": {"created_at": datetime.now(timezone.utc).isoformat()}},
        upsert=True,
    )
    return get_my_customer_profile(current_user)


@router.get("/{customer_id}")
def get_customer_profile(
    customer_id: str,
    current_user: AuthenticatedUser = Depends(require_authenticated_user),
):
    if current_user.role != "admin" and current_user.user_id != customer_id:
        raise HTTPException(status_code=403, detail="You cannot access another customer's profile")
    db = db_or_503()
    users = get_users_collection()
    if not ObjectId.is_valid(customer_id) or users is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    user_doc = users.find_one({"_id": ObjectId(customer_id)})
    if not user_doc:
        raise HTTPException(status_code=404, detail="Customer not found")
    profile = db["customer_profiles"].find_one({"user_id": customer_id}) or {}
    return _build_customer_record(user_doc, profile)


@router.get("/{customer_id}/appointments")
def customer_appointment_history(
    customer_id: str,
    current_user: AuthenticatedUser = Depends(require_authenticated_user),
):
    if current_user.role != "admin" and current_user.user_id != customer_id:
        raise HTTPException(status_code=403, detail="You cannot access another customer's appointment history")
    db = db_or_503()
    doctor_map = {
        doc["doctor_id"]: doc
        for doc in db["doctors"].find({}, {"_id": 0, "doctor_id": 1, "name": 1, "department": 1, "specialization": 1})
        if doc.get("doctor_id")
    }
    docs = db["appointments"].find({"user_id": customer_id}).sort("appointment_start", -1)
    result = []
    for doc in docs:
        doc.pop("_id", None)
        doctor = doctor_map.get(doc.get("doctor_id"))
        if doctor:
            if not doc.get("doctor_name"):
                doc["doctor_name"] = doctor.get("name")
            if not doc.get("department"):
                doc["department"] = doctor.get("department") or doctor.get("specialization")
        result.append(doc)
    return {"customer_id": customer_id, "appointments": result}


@router.get("")
def list_customers(current_admin: AuthenticatedUser = Depends(require_admin)):
    db = db_or_503()
    users = get_users_collection()
    if users is None:
        raise HTTPException(status_code=503, detail="MongoDB connection unavailable")
    profiles_by_user = {
        prof.get("user_id"): prof
        for prof in db["customer_profiles"].find({})
        if prof.get("user_id")
    }
    result = []
    for user_doc in users.find({"role": "user"}, {"password_hash": 0}):
        user_id = str(user_doc["_id"])
        result.append(_build_customer_record(user_doc, profiles_by_user.get(user_id)))
    return {"customers": result}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_customer(
    payload: AdminCustomerCreate,
    current_admin: AuthenticatedUser = Depends(require_admin),
):
    db = db_or_503()
    users = get_users_collection()
    if users is None:
        raise HTTPException(status_code=503, detail="MongoDB connection unavailable")

    email = payload.email.strip().lower()
    if users.find_one({"email": email}):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    raw_password = payload.password or secrets.token_urlsafe(16)
    now_iso = datetime.now(timezone.utc).isoformat()
    user_doc = {
        "name": payload.name.strip(),
        "email": email,
        "password_hash": hash_password(raw_password),
        "role": UserRole.USER.value,
        "created_at": now_iso,
    }
    try:
        res = users.insert_one(user_doc)
        user_doc["_id"] = res.inserted_id
    except DuplicateKeyError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    user_id = str(user_doc["_id"])
    ec = payload.emergency_contact
    if isinstance(ec, EmergencyContactPayload):
        ec_value: Any = ec.model_dump()
    else:
        ec_value = ec

    profile_doc = {
        "user_id": user_id,
        "gender": payload.gender or "Female",
        "date_of_birth": payload.date_of_birth,
        "blood_group": payload.blood_group or "O+",
        "phone": payload.phone,
        "address": payload.address,
        "city": payload.city or "",
        "registration_date": payload.registration_date or now_iso[:10],
        "status": payload.status or "Active",
        "medical_conditions": payload.medical_conditions or [],
        "allergies": payload.allergies or [],
        "medications": payload.medications or [],
        "emergency_contact": ec_value,
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    db["customer_profiles"].insert_one(dict(profile_doc))
    return {"message": "Patient created successfully", "customer": _build_customer_record(user_doc, profile_doc)}


@router.put("/{customer_id}")
def update_customer(
    customer_id: str,
    payload: AdminCustomerUpdate,
    current_admin: AuthenticatedUser = Depends(require_admin),
):
    db = db_or_503()
    users = get_users_collection()
    if not ObjectId.is_valid(customer_id) or users is None:
        raise HTTPException(status_code=404, detail="Customer not found")

    user_doc = users.find_one({"_id": ObjectId(customer_id)})
    if not user_doc:
        raise HTTPException(status_code=404, detail="Customer not found")

    changes = payload.model_dump(exclude_unset=True)
    user_updates: dict[str, Any] = {}
    if "name" in changes and changes["name"] is not None:
        user_updates["name"] = changes.pop("name").strip()
    if "email" in changes and changes["email"] is not None:
        new_email = changes.pop("email").strip().lower()
        existing = users.find_one({"email": new_email, "_id": {"$ne": ObjectId(customer_id)}})
        if existing:
            raise HTTPException(status_code=409, detail="Email is already registered to another patient")
        user_updates["email"] = new_email

    if user_updates:
        users.update_one({"_id": ObjectId(customer_id)}, {"$set": user_updates})
        user_doc.update(user_updates)

    if "emergency_contact" in changes and isinstance(changes["emergency_contact"], dict):
        pass
    now_iso = datetime.now(timezone.utc).isoformat()
    if changes:
        changes["updated_at"] = now_iso
        db["customer_profiles"].update_one(
            {"user_id": customer_id},
            {
                "$set": {**changes, "user_id": customer_id},
                "$setOnInsert": {"created_at": now_iso},
            },
            upsert=True,
        )

    profile = db["customer_profiles"].find_one({"user_id": customer_id}) or {}
    return {"message": "Patient updated successfully", "customer": _build_customer_record(user_doc, profile)}


@router.patch("/{customer_id}/status")
def update_customer_status(
    customer_id: str,
    payload: CustomerStatusUpdate,
    current_admin: AuthenticatedUser = Depends(require_admin),
):
    db = db_or_503()
    users = get_users_collection()
    if not ObjectId.is_valid(customer_id) or users is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    user_doc = users.find_one({"_id": ObjectId(customer_id)})
    if not user_doc:
        raise HTTPException(status_code=404, detail="Customer not found")

    now_iso = datetime.now(timezone.utc).isoformat()
    db["customer_profiles"].update_one(
        {"user_id": customer_id},
        {
            "$set": {"status": payload.status, "user_id": customer_id, "updated_at": now_iso},
            "$setOnInsert": {"created_at": now_iso},
        },
        upsert=True,
    )
    profile = db["customer_profiles"].find_one({"user_id": customer_id}) or {}
    return {"message": "Patient status updated", "customer": _build_customer_record(user_doc, profile)}


@router.delete("/{customer_id}")
def delete_customer(
    customer_id: str,
    current_admin: AuthenticatedUser = Depends(require_admin),
):
    db = db_or_503()
    users = get_users_collection()
    if not ObjectId.is_valid(customer_id) or users is None:
        raise HTTPException(status_code=404, detail="Customer not found")

    result = users.delete_one({"_id": ObjectId(customer_id), "role": "user"})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Customer not found")

    db["customer_profiles"].delete_one({"user_id": customer_id})
    return {"message": "Patient removed successfully", "user_id": customer_id}

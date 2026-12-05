"""Derives and caches user-facing Hospital Information from uploaded Knowledge Base PDFs."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import re
from typing import Any

from config import GROQ_API_KEY, GROQ_MODEL, RAG_DEFAULT_BUSINESS_ID
from database.mongodb import get_db
from services.vector_store import get_collection_chunks

logger = logging.getLogger(__name__)

DEFAULT_HOSPITAL_INFO: dict[str, Any] = {
    "hospital_name": "City Care Multi-Speciality Hospital",
    "tagline": "NABH Accredited Multi-Speciality Medical Center",
    "description": (
        "City Care Multi-Speciality Hospital is a 250-bed NABH-accredited medical center "
        "providing outpatient consultations, advanced diagnostics, surgical care, and "
        "round-the-clock emergency and trauma services."
    ),
    "address": "123 Health Street, Indiranagar, Bengaluru, Karnataka - 560038",
    "landmark": "Opposite Indiranagar Metro Station (Gate 2), 100 Feet Road",
    "directions": (
        "2-minute walk from Indiranagar Metro Station (Purple Line). Accessible by BMTC "
        "buses along 100 Feet Road and Old Madras Road."
    ),
    "parking": (
        "Multi-level basement parking for cars and two-wheelers (free for the first 2 hours "
        "for patients; complimentary valet parking at the main entrance)."
    ),
    "wheelchair_accessible": True,
    "phone": "+91-80-4000-1000",
    "email": "info@citycarehospital.com",
    "website": "https://citycarehospital.com",
    "outpatient_hours": [
        "Mon – Fri: 9:00 AM – 8:00 PM (OPD Consultations)",
        "Sat: 9:00 AM – 6:00 PM (OPD Consultations)",
        "Sun: 10:00 AM – 2:00 PM (General Medicine & Urgent OPD)",
    ],
    "visiting_hours": {
        "general_ward": "11:00 AM – 1:00 PM and 5:00 PM – 7:00 PM daily (max 2 visitors per patient)",
        "icu_ccu": "11:30 AM – 12:00 PM and 5:30 PM – 6:00 PM daily (immediate family only, 1 visitor at a time)",
        "pediatrics_nicu": "Parents allowed 24/7; other visitors 5:00 PM – 6:30 PM",
    },
    "pharmacy_hours": "Open 24/7 (Ground Floor, Main Lobby — prescription & OTC medicines)",
    "lab_diagnostic_hours": (
        "Blood collection & Pathology: 7:00 AM – 8:00 PM daily (fasting samples from 7:00 AM); "
        "Emergency Lab, X-Ray, CT & MRI: 24/7"
    ),
    "holiday_policy": (
        "Emergency, ICU, Pharmacy, and Ambulance services remain open 24/7 on all public holidays. "
        "Scheduled OPD clinics run on Sunday hours (10:00 AM – 2:00 PM) on public holidays."
    ),
    "emergency_badge": "24/7 Emergency Care",
    "emergency_title": "Immediate medical assistance",
    "emergency_description": (
        "Our emergency and trauma unit operates 24 hours a day with cardiologists, "
        "trauma surgeons, ICU beds, and ALS ambulances on standby."
    ),
    "emergency_helpline": "+91-80-4000-1111",
    "ambulance_number": "+91-80-4000-1080",
    "national_emergency": "112",
    "consultation_fees": {
        "general_physician": "INR 500",
        "specialist_opd": "INR 800 – INR 1,000",
        "emergency_triage": "INR 1,200",
        "follow_up_policy": "One free follow-up visit within 7 days of initial consultation",
    },
    "insurance_and_billing": (
        "Cashless hospitalization accepted with major insurers and TPAs including Star Health, "
        "HDFC ERGO, ICICI Lombard, Niva Bupa, Medi Assist, and Ayushman Bharat. "
        "OPD payments accepted via UPI, Credit/Debit Cards, Net Banking, and Cash."
    ),
    "facilities": [
        "24/7 Emergency & Trauma Center (Ground Floor)",
        "24/7 In-House Pharmacy (Ground Floor)",
        "NABL-Accredited Pathology Lab & Radiology (MRI, CT, Ultrasound, Digital X-Ray — 1st Floor)",
        "ICU, CCU, and NICU Critical Care Units (2nd Floor)",
        "Patient Cafeteria & Canteen (Ground Floor, 7:00 AM – 10:00 PM)",
        "Wheelchair Assistance, Elevators, and Basement Valet Parking",
    ],
    "departments": [
        {
            "title": "General Medicine",
            "floor": "1st Floor, Wing A",
            "desc": "Routine physicals, fever/infection care, preventive healthcare, and primary diagnosis.",
        },
        {
            "title": "Cardiology",
            "floor": "2nd Floor, Heart Center",
            "desc": "Heart care, ECG, Echo, TMT diagnostics, and hypertension management.",
        },
        {
            "title": "Dermatology",
            "floor": "1st Floor, Wing B",
            "desc": "Specialized skin, rash, allergy, hair, and clinical dermatology consultations.",
        },
        {
            "title": "Pediatrics",
            "floor": "1st Floor, Child Care Wing",
            "desc": "Child healthcare, vaccinations, newborn care, and developmental monitoring.",
        },
        {
            "title": "Orthopedics",
            "floor": "2nd Floor, Wing B",
            "desc": "Joint, bone, fracture care, sports injuries, and physiotherapy rehabilitation.",
        },
        {
            "title": "Neurology",
            "floor": "3rd Floor, Neuro Center",
            "desc": "Neurological diagnosis, migraine/headache clinics, stroke recovery, and nerve care.",
        },
    ],
    "highlights": [
        {"label": "Location", "value": "123 Health Street, Indiranagar, Bengaluru (Opposite Indiranagar Metro Gate 2)"},
        {"label": "OPD & Visiting Hours", "value": "OPD: Mon–Fri 9 AM–8 PM, Sat 9 AM–6 PM, Sun 10 AM–2 PM | Visiting: 11 AM–1 PM & 5 PM–7 PM"},
        {"label": "Pharmacy & Diagnostics", "value": "24/7 Pharmacy & Emergency Imaging | Lab Collection: 7 AM–8 PM daily"},
        {"label": "Fees & Insurance", "value": "OPD: INR 500 (General), INR 800–1,000 (Specialist) | Cashless TPAs & UPI accepted"},
    ],
}

_KNOWN_DEPARTMENTS = [
    ("General Medicine", "Primary care, routine checkups, and preventive medicine."),
    ("Cardiology", "Heart care, ECG diagnostics, and cardiac consultations."),
    ("Dermatology", "Skin, hair, and clinical dermatology services."),
    ("Pediatrics", "Child healthcare, immunizations, and pediatric consultations."),
    ("Orthopedics", "Bone, joint, fracture care, and rehabilitation."),
    ("Neurology", "Neurological diagnosis and headache management."),
    ("Gynecology", "Women's health, maternity, and obstetrics care."),
    ("ENT", "Ear, nose, and throat diagnosis and treatment."),
    ("Ophthalmology", "Eye care, vision testing, and ophthalmic services."),
    ("Emergency", "24/7 emergency and trauma care."),
    ("Radiology", "Imaging, X-ray, ultrasound, and diagnostic scans."),
    ("Pharmacy", "In-house pharmacy and prescription fulfillment."),
]


def _resolve_business_id(business_id: str | None = None) -> str:
    return (business_id or "").strip() or RAG_DEFAULT_BUSINESS_ID or "demo-business-001"


def _clean_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def _heuristic_extract_hospital_info(combined_text: str, docs: list[dict]) -> dict[str, Any]:
    """Deterministic fallback extractor when LLM structured extraction is unavailable."""
    info = {
        **DEFAULT_HOSPITAL_INFO,
        "departments": list(DEFAULT_HOSPITAL_INFO["departments"]),
        "highlights": [],
    }
    lines = _clean_lines(combined_text)

    for line in lines[:20]:
        if len(line) <= 80 and ("hospital" in line.lower() or "clinic" in line.lower() or "medical" in line.lower()):
            info["hospital_name"] = line
            break

    email_match = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", combined_text)
    if email_match:
        info["email"] = email_match.group(0)

    phone_matches = re.findall(r"(?:\+?\d[\d\s\-().]{7,18}\d|1-800-[A-Z0-9-]+)", combined_text)
    if phone_matches:
        info["phone"] = phone_matches[0].strip()
        for candidate in phone_matches:
            if "911" in candidate or "1800" in candidate.replace("-", "") or "1-800" in candidate:
                info["emergency_helpline"] = candidate.strip()
                break

    for line in lines:
        lower = line.lower()
        if any(k in lower for k in ("address:", "location:", "situated at", "located at")):
            cleaned = re.sub(r"^(?:address|location)\s*:\s*", "", line, flags=re.IGNORECASE).strip()
            if len(cleaned) > 8:
                info["address"] = cleaned
                break

    hours_lines: list[str] = []
    for line in lines:
        lower = line.lower()
        if any(k in lower for k in ("am", "pm", "mon", "tue", "wed", "thu", "fri", "sat", "sun", "opd", "hours", "timing")):
            if len(line) <= 100 and line not in hours_lines:
                hours_lines.append(line)
            if len(hours_lines) >= 3:
                break
    if hours_lines:
        info["outpatient_hours"] = hours_lines

    found_depts = []
    lower_all = combined_text.lower()
    for dept_name, default_desc in _KNOWN_DEPARTMENTS:
        if dept_name.lower() in lower_all:
            found_depts.append({"title": dept_name, "desc": default_desc})
    if found_depts:
        info["departments"] = found_depts[:6]

    highlights: list[dict[str, str]] = []
    for label, keywords in (
        ("Visiting & OPD Hours", ("visiting", "opd", "timing", "hours")),
        ("Pharmacy & Labs", ("pharmacy", "lab", "diagnostic")),
        ("Parking & Access", ("parking", "valet", "wheelchair")),
        ("Insurance & Billing", ("insurance", "cashless", "consultation fee", "fee")),
    ):
        for line in lines:
            if any(kw in line.lower() for kw in keywords) and len(line) > 15:
                highlights.append({"label": label, "value": line[:220]})
                break

    if not highlights and lines:
        highlights.append({
            "label": f"From {docs[0].get('filename', 'Knowledge Base PDF')}",
            "value": " ".join(lines[:3])[:260],
        })

    info["highlights"] = highlights[:4]
    if lines:
        summary_lines = [l for l in lines if len(l) > 30][:2]
        if summary_lines:
            info["description"] = " ".join(summary_lines)[:320]

    return info


def _llm_extract_hospital_info(combined_text: str) -> dict[str, Any] | None:
    if not GROQ_API_KEY or not combined_text.strip():
        return None

    try:
        from langchain_groq import ChatGroq

        llm = ChatGroq(
            model=GROQ_MODEL,
            api_key=GROQ_API_KEY,
            temperature=0.0,
            max_tokens=700,
            request_timeout=8.0,
            max_retries=0,
        )
        prompt = (
            "Extract hospital information strictly from the provided Knowledge Base PDF text. "
            "Return ONLY a valid JSON object with these keys:\n"
            '- "hospital_name": string\n'
            '- "tagline": string (short accreditation/subtitle, or empty string)\n'
            '- "description": string (1-2 sentence overview)\n'
            '- "address": string\n'
            '- "phone": string\n'
            '- "email": string\n'
            '- "outpatient_hours": array of short strings\n'
            '- "emergency_badge": string (e.g. "24/7 Emergency Care")\n'
            '- "emergency_title": string\n'
            '- "emergency_description": string\n'
            '- "emergency_helpline": string\n'
            '- "departments": array of up to 6 {"title": string, "desc": string} objects\n'
            '- "highlights": array of up to 4 {"label": string, "value": string} objects '
            "(key patient info from the PDFs such as visiting hours, consultation fees, pharmacy, parking, insurance)\n\n"
            "If a field is not mentioned in the text, use an empty string or empty array.\n\n"
            f"KNOWLEDGE BASE TEXT:\n{combined_text[:10000]}"
        )
        response = llm.invoke(
            [("human", prompt)],
            response_format={"type": "json_object"},
        )
        raw = response.content if isinstance(response.content, str) else ""
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except Exception as exc:
        logger.warning("LLM hospital info extraction skipped, using heuristic fallback: %r", exc)
    return None


def _clean_ui_text(value: str) -> str:
    """Strip PDF bullet artifacts, line-break hyphens, and excess whitespace."""
    if not isinstance(value, str):
        return ""
    cleaned = re.sub(r"-\s*\n\s*", "", value)
    cleaned = re.sub(r"^[\s•●▪◦\-–—*]+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _format_sentence(value: str) -> str:
    cleaned = _clean_ui_text(value)
    if not cleaned:
        return ""
    if cleaned[0].islower():
        cleaned = cleaned[0].upper() + cleaned[1:]
    if cleaned[-1] not in ".!?":
        cleaned = f"{cleaned}."
    return cleaned


def _format_hospital_info_for_ui(info: dict[str, Any]) -> dict[str, Any]:
    """Normalize and format extracted hospital info fields for clean UI display."""
    formatted = dict(info)

    for key in ("hospital_name", "tagline", "address", "phone", "email", "emergency_badge", "emergency_title", "emergency_helpline"):
        if isinstance(formatted.get(key), str):
            formatted[key] = _clean_ui_text(formatted[key])

    for key in ("description", "emergency_description"):
        if isinstance(formatted.get(key), str) and formatted[key].strip():
            formatted[key] = _format_sentence(formatted[key])

    hours = formatted.get("outpatient_hours")
    if isinstance(hours, list):
        clean_hours: list[str] = []
        for item in hours:
            line = _clean_ui_text(str(item))
            line = re.sub(r"^(?:opd|outpatient)\s*hours\s*:\s*", "", line, flags=re.IGNORECASE).strip()
            if line and line not in clean_hours:
                clean_hours.append(line)
        formatted["outpatient_hours"] = clean_hours[:5]

    depts = formatted.get("departments")
    if isinstance(depts, list):
        clean_depts: list[dict[str, str]] = []
        for dept in depts:
            if not isinstance(dept, dict):
                continue
            title = _clean_ui_text(str(dept.get("title", "")))
            desc = _format_sentence(str(dept.get("desc", "")))
            if title:
                clean_depts.append({"title": title, "desc": desc})
        formatted["departments"] = clean_depts[:6]

    highlights = formatted.get("highlights")
    if isinstance(highlights, list):
        clean_hl: list[dict[str, str]] = []
        for item in highlights:
            if not isinstance(item, dict):
                continue
            label = _clean_ui_text(str(item.get("label", "")))
            val = _format_sentence(str(item.get("value", "")))
            if label and val:
                clean_hl.append({"label": label, "value": val})
        formatted["highlights"] = clean_hl[:4]

    return formatted


def _format_source_docs(docs: list[dict]) -> list[dict[str, Any]]:
    return [
        {
            "doc_id": doc.get("doc_id") or str(doc.get("_id", "")),
            "filename": doc.get("filename", "unknown.pdf"),
            "category": doc.get("category", "General Documents"),
            "description": doc.get("description", ""),
            "page_count": doc.get("page_count", 0),
            "upload_date": doc.get("upload_date", ""),
        }
        for doc in docs
    ]


def extract_hospital_info_from_documents(
    docs: list[dict],
    business_id: str,
) -> dict[str, Any]:
    """Build structured hospital info from active knowledge documents (or defaults if empty)."""
    if not docs:
        return {
            **DEFAULT_HOSPITAL_INFO,
            "business_id": business_id,
            "has_documents": False,
            "source_documents": [],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

    text_parts: list[str] = []
    for doc in docs:
        raw = (doc.get("raw_text") or "").strip()
        if raw:
            text_parts.append(f"=== {doc.get('filename', 'Document')} ===\n{raw}")

    if not text_parts:
        qdrant_chunks = get_collection_chunks(business_id, limit=30)
        for chunk in qdrant_chunks:
            chunk_text = (chunk.get("text") or "").strip()
            if chunk_text:
                text_parts.append(chunk_text)

    if not text_parts:
        for doc in docs:
            desc = (doc.get("description") or "").strip()
            if desc:
                text_parts.append(f"{doc.get('filename', 'Document')}: {desc}")

    combined_text = "\n\n".join(text_parts)
    heuristic = _heuristic_extract_hospital_info(combined_text, docs)
    llm_data = _llm_extract_hospital_info(combined_text)

    merged: dict[str, Any] = dict(heuristic)
    if llm_data:
        for key in (
            "hospital_name",
            "tagline",
            "description",
            "address",
            "phone",
            "email",
            "emergency_badge",
            "emergency_title",
            "emergency_description",
            "emergency_helpline",
        ):
            val = llm_data.get(key)
            if isinstance(val, str) and val.strip():
                merged[key] = val.strip()

        hours = llm_data.get("outpatient_hours")
        if isinstance(hours, list):
            cleaned_hours = [str(item).strip() for item in hours if str(item).strip()]
            if cleaned_hours:
                merged["outpatient_hours"] = cleaned_hours[:5]

        depts = llm_data.get("departments")
        if isinstance(depts, list):
            cleaned_depts = [
                {
                    "title": str(d.get("title", "")).strip(),
                    "desc": str(d.get("desc", "")).strip(),
                }
                for d in depts
                if isinstance(d, dict) and str(d.get("title", "")).strip()
            ]
            if cleaned_depts:
                merged["departments"] = cleaned_depts[:6]

        highlights = llm_data.get("highlights")
        if isinstance(highlights, list):
            cleaned_hl = [
                {
                    "label": str(h.get("label", "")).strip(),
                    "value": str(h.get("value", "")).strip(),
                }
                for h in highlights
                if isinstance(h, dict)
                and str(h.get("label", "")).strip()
                and str(h.get("value", "")).strip()
            ]
            if cleaned_hl:
                merged["highlights"] = cleaned_hl[:4]

    return _format_hospital_info_for_ui({
        **merged,
        "business_id": business_id,
        "has_documents": True,
        "source_documents": _format_source_docs(docs),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })


def refresh_hospital_info_from_db(business_id: str | None = None) -> dict[str, Any]:
    """Recompute hospital_info from active knowledge_documents and persist to MongoDB."""
    bid = _resolve_business_id(business_id)
    db = get_db()
    if db is None:
        return {
            **DEFAULT_HOSPITAL_INFO,
            "business_id": bid,
            "has_documents": False,
            "source_documents": [],
        }

    active_docs = list(
        db["knowledge_documents"]
        .find({"status": {"$ne": "Draft"}})
        .sort("created_at", -1)
    )
    info = extract_hospital_info_from_documents(active_docs, bid)
    db["hospital_info"].update_one(
        {"business_id": bid},
        {"$set": info},
        upsert=True,
    )
    return info


def get_hospital_info(business_id: str | None = None) -> dict[str, Any]:
    """Return cached hospital_info (building it on demand from active Knowledge Base PDFs)."""
    bid = _resolve_business_id(business_id)
    db = get_db()
    if db is None:
        return {
            **DEFAULT_HOSPITAL_INFO,
            "business_id": bid,
            "has_documents": False,
            "source_documents": [],
        }

    active_docs = list(
        db["knowledge_documents"]
        .find({"status": {"$ne": "Draft"}})
        .sort("created_at", -1)
    )
    cached = db["hospital_info"].find_one({"business_id": bid}, {"_id": 0})

    active_ids = [d.get("doc_id") for d in active_docs]
    cached_ids = [d.get("doc_id") for d in (cached or {}).get("source_documents", [])]

    if cached is not None and cached_ids == active_ids:
        return cached

    return refresh_hospital_info_from_db(bid)


# ---------------------------------------------------------------------------
# Cached LLM Context Builder (60s TTL) & Direct MongoDB Upsert
# ---------------------------------------------------------------------------
_HOSPITAL_LLM_CACHE: dict[str, tuple[float, str]] = {}
_HOSPITAL_LLM_CACHE_TTL_S = 60.0


def invalidate_hospital_info_cache(business_id: str | None = None) -> None:
    if business_id:
        _HOSPITAL_LLM_CACHE.pop(_resolve_business_id(business_id), None)
    else:
        _HOSPITAL_LLM_CACHE.clear()


def upsert_hospital_info(
    updates: dict[str, Any],
    business_id: str | None = None,
) -> dict[str, Any]:
    """Update hospital_info directly in MongoDB and clear the LLM context cache."""
    bid = _resolve_business_id(business_id)
    db = get_db()
    if db is None:
        raise RuntimeError("MongoDB connection unavailable")

    existing = db["hospital_info"].find_one({"business_id": bid}, {"_id": 0}) or {
        **DEFAULT_HOSPITAL_INFO,
        "business_id": bid,
        "has_documents": False,
        "source_documents": [],
    }
    clean_updates = {k: v for k, v in updates.items() if k not in ("_id", "business_id")}
    merged = {
        **existing,
        **clean_updates,
        "business_id": bid,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    db["hospital_info"].update_one(
        {"business_id": bid},
        {"$set": merged},
        upsert=True,
    )
    invalidate_hospital_info_cache(bid)
    return merged


def format_hospital_info_for_llm(business_id: str | None = None) -> str:
    """Return an in-depth, database-backed Hospital Information block for the LLM."""
    import time as _time

    bid = _resolve_business_id(business_id)
    now_mono = _time.monotonic()
    cached_entry = _HOSPITAL_LLM_CACHE.get(bid)
    if cached_entry and now_mono < cached_entry[0]:
        return cached_entry[1]

    info: dict[str, Any] = dict(DEFAULT_HOSPITAL_INFO)
    db = get_db()
    if db is not None:
        stored = db["hospital_info"].find_one({"business_id": bid}, {"_id": 0})
        if stored:
            # Merge stored MongoDB fields over defaults so any newly added fields are included
            info.update({k: v for k, v in stored.items() if v is not None})

    lines: list[str] = [
        f"Hospital Name: {info.get('hospital_name', 'City Care Multi-Speciality Hospital')}",
    ]
    if info.get("tagline"):
        lines.append(f"Tagline: {info['tagline']}")
    if info.get("description"):
        lines.append(f"Overview: {info['description']}")

    # Location & Access
    if info.get("address"):
        lines.append(f"Address / Location: {info['address']}")
    if info.get("landmark"):
        lines.append(f"Landmark: {info['landmark']}")
    if info.get("directions"):
        lines.append(f"Directions: {info['directions']}")
    if info.get("parking"):
        lines.append(f"Parking: {info['parking']}")

    # Contacts
    contact_parts = []
    if info.get("phone"):
        contact_parts.append(f"Front Desk: {info['phone']}")
    if info.get("email"):
        contact_parts.append(f"Email: {info['email']}")
    if info.get("website"):
        contact_parts.append(f"Website: {info['website']}")
    if contact_parts:
        lines.append("Contact: " + " | ".join(contact_parts))

    # Timings & Dates
    opd = info.get("outpatient_hours") or []
    if opd:
        lines.append("OPD / Outpatient Timings: " + "; ".join(str(x) for x in opd))

    visiting = info.get("visiting_hours")
    if isinstance(visiting, dict) and visiting:
        v_parts = [f"{k.replace('_', ' ').title()}: {v}" for k, v in visiting.items() if v]
        if v_parts:
            lines.append("Visiting Hours: " + " | ".join(v_parts))
    elif isinstance(visiting, str) and visiting.strip():
        lines.append(f"Visiting Hours: {visiting.strip()}")

    if info.get("pharmacy_hours"):
        lines.append(f"Pharmacy Timings: {info['pharmacy_hours']}")
    if info.get("lab_diagnostic_hours"):
        lines.append(f"Lab & Diagnostics Timings: {info['lab_diagnostic_hours']}")
    if info.get("holiday_policy"):
        lines.append(f"Public Holidays & Sunday Policy: {info['holiday_policy']}")

    # Emergency
    em_parts = [
        f"{info.get('emergency_badge', '24/7 Emergency Care')}: {info.get('emergency_description', '')}".strip()
    ]
    if info.get("emergency_helpline"):
        em_parts.append(f"Emergency Desk: {info['emergency_helpline']}")
    if info.get("ambulance_number"):
        em_parts.append(f"Ambulance: {info['ambulance_number']}")
    if info.get("national_emergency"):
        em_parts.append(f"National Helpline: {info['national_emergency']}")
    lines.append("Emergency Services: " + " | ".join(em_parts))

    # Fees & Insurance
    fees = info.get("consultation_fees")
    if isinstance(fees, dict) and fees:
        f_parts = [f"{k.replace('_', ' ').title()}: {v}" for k, v in fees.items() if v]
        if f_parts:
            lines.append("Consultation Fees: " + " | ".join(f_parts))
    elif isinstance(fees, str) and fees.strip():
        lines.append(f"Consultation Fees: {fees.strip()}")

    if info.get("insurance_and_billing"):
        lines.append(f"Insurance & Billing: {info['insurance_and_billing']}")

    # Facilities
    facilities = info.get("facilities") or []
    if facilities:
        lines.append("Facilities: " + "; ".join(str(f) for f in facilities))

    # Departments
    depts = info.get("departments") or []
    if depts:
        dept_strs = []
        for d in depts:
            if isinstance(d, dict) and d.get("title"):
                fl = f" [{d['floor']}]" if d.get("floor") else ""
                desc = f" — {d['desc']}" if d.get("desc") else ""
                dept_strs.append(f"{d['title']}{fl}{desc}")
        if dept_strs:
            lines.append("Departments: " + "; ".join(dept_strs))

    # Any extra custom highlights
    highlights = info.get("highlights") or []
    for h in highlights:
        if isinstance(h, dict) and h.get("label") and h.get("value"):
            lines.append(f"{h['label']}: {h['value']}")

    result = "\n".join(lines)
    _HOSPITAL_LLM_CACHE[bid] = (now_mono + _HOSPITAL_LLM_CACHE_TTL_S, result)
    return result

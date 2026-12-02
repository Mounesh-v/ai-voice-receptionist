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
    "hospital_name": "City Care Hospital",
    "tagline": "NABH Accredited Multi-Speciality Medical Center",
    "description": (
        "City Care Hospital provides patient-centered care supported by diagnostic "
        "facilities and round-the-clock emergency medical teams."
    ),
    "address": "123, Health Street, New York, USA - 10001",
    "phone": "+1 234 567 8900",
    "email": "info@citycarehospital.com",
    "outpatient_hours": [
        "Mon – Sat: 9:00 AM – 8:00 PM",
        "Sun: 10:00 AM – 2:00 PM",
    ],
    "emergency_badge": "24/7 Emergency Care",
    "emergency_title": "Immediate medical assistance",
    "emergency_description": (
        "Our emergency and trauma unit operates 24 hours a day with cardiologists, "
        "trauma surgeons, and ambulances on standby."
    ),
    "emergency_helpline": "1-800-CARE-911",
    "departments": [
        {
            "title": "General Medicine",
            "desc": "Routine physicals, preventive healthcare, and primary diagnosis.",
        },
        {
            "title": "Cardiology",
            "desc": "Heart care, ECG diagnostics, and hypertension management.",
        },
        {
            "title": "Dermatology",
            "desc": "Specialized skin, hair, and clinical dermatology consultations.",
        },
        {
            "title": "Pediatrics",
            "desc": "Child healthcare, vaccinations, and developmental monitoring.",
        },
        {
            "title": "Orthopedics",
            "desc": "Joint, bone, fracture care, and rehabilitation therapy.",
        },
        {
            "title": "Neurology",
            "desc": "Neurological diagnosis, headache clinics, and recovery care.",
        },
    ],
    "highlights": [],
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

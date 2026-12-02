"use client";

import { useEffect, useState } from "react";
import {
  MapPin,
  Phone,
  Mail,
  Clock,
  Building2,
  Stethoscope,
  HeartPulse,
  UserCheck,
  ShieldAlert,
  Calendar,
  FileText,
  Sparkles,
} from "lucide-react";
import { apiRequest } from "../../lib/api";

const FALLBACK_INFO = {
  hospital_name: "City Care Hospital",
  tagline: "NABH Accredited Multi-Speciality Medical Center",
  description:
    "City Care Hospital provides patient-centered care supported by diagnostic facilities and round-the-clock emergency medical teams.",
  address: "123, Health Street, New York, USA - 10001",
  phone: "+1 234 567 8900",
  email: "info@citycarehospital.com",
  outpatient_hours: [
    "Mon – Sat: 9:00 AM – 8:00 PM",
    "Sun: 10:00 AM – 2:00 PM",
  ],
  emergency_badge: "24/7 Emergency Care",
  emergency_title: "Immediate medical assistance",
  emergency_description:
    "Our emergency and trauma unit operates 24 hours a day with cardiologists, trauma surgeons, and ambulances on standby.",
  emergency_helpline: "1-800-CARE-911",
  departments: [
    {
      title: "General Medicine",
      desc: "Routine physicals, preventive healthcare, and primary diagnosis.",
    },
    {
      title: "Cardiology",
      desc: "Heart care, ECG diagnostics, and hypertension management.",
    },
    {
      title: "Dermatology",
      desc: "Specialized skin, hair, and clinical dermatology consultations.",
    },
    {
      title: "Pediatrics",
      desc: "Child healthcare, vaccinations, and developmental monitoring.",
    },
    {
      title: "Orthopedics",
      desc: "Joint, bone, fracture care, and rehabilitation therapy.",
    },
    {
      title: "Neurology",
      desc: "Neurological diagnosis, headache clinics, and recovery care.",
    },
  ],
  highlights: [],
  has_documents: false,
  source_documents: [],
};

function cleanUiText(value) {
  if (typeof value !== "string") return "";
  return value
    .replace(/-\s*\n\s*/g, "")
    .replace(/^[\s•●▪◦\-–—*]+/, "")
    .replace(/\s+/g, " ")
    .trim();
}

function formatSentence(value) {
  const cleaned = cleanUiText(value);
  if (!cleaned) return "";
  const capitalized = cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
  return /[.!?]$/.test(capitalized) ? capitalized : `${capitalized}.`;
}

function formatUploadDate(dateStr) {
  if (!dateStr) return "";
  const parsed = new Date(dateStr);
  if (Number.isNaN(parsed.getTime())) return dateStr;
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(parsed);
}

function formatHospitalInfoForUi(raw) {
  const base = { ...FALLBACK_INFO, ...(raw && typeof raw === "object" ? raw : {}) };

  const hours = Array.isArray(base.outpatient_hours)
    ? base.outpatient_hours
        .map((line) =>
          cleanUiText(String(line)).replace(/^(?:opd|outpatient)\s*hours\s*:\s*/i, ""),
        )
        .filter(Boolean)
    : [];

  const departments = Array.isArray(base.departments)
    ? base.departments
        .filter((d) => d && cleanUiText(d.title))
        .map((d) => ({
          title: cleanUiText(d.title),
          desc: formatSentence(d.desc) || "Specialized clinical consultation and care.",
        }))
    : [];

  const highlights = Array.isArray(base.highlights)
    ? base.highlights
        .filter((h) => h && cleanUiText(h.label) && cleanUiText(h.value))
        .map((h) => ({
          label: cleanUiText(h.label),
          value: formatSentence(h.value),
        }))
    : [];

  const sourceDocs = Array.isArray(base.source_documents)
    ? base.source_documents.map((doc) => ({
        ...doc,
        filename: cleanUiText(doc.filename || "Knowledge Document"),
        category: cleanUiText(doc.category || "General Documents"),
        formattedDate: formatUploadDate(doc.upload_date),
      }))
    : [];

  return {
    ...base,
    hospital_name: cleanUiText(base.hospital_name) || FALLBACK_INFO.hospital_name,
    tagline: cleanUiText(base.tagline),
    description: formatSentence(base.description) || FALLBACK_INFO.description,
    address: cleanUiText(base.address),
    phone: cleanUiText(base.phone),
    email: cleanUiText(base.email),
    outpatient_hours: hours.length ? hours : FALLBACK_INFO.outpatient_hours,
    emergency_badge: cleanUiText(base.emergency_badge) || FALLBACK_INFO.emergency_badge,
    emergency_title: cleanUiText(base.emergency_title) || FALLBACK_INFO.emergency_title,
    emergency_description:
      formatSentence(base.emergency_description) || FALLBACK_INFO.emergency_description,
    emergency_helpline: cleanUiText(base.emergency_helpline) || FALLBACK_INFO.emergency_helpline,
    departments: departments.length ? departments : FALLBACK_INFO.departments,
    highlights,
    source_documents: sourceDocs,
  };
}

function departmentIcon(title) {
  const lower = (title || "").toLowerCase();
  if (lower.includes("cardio") || lower.includes("heart")) return HeartPulse;
  if (lower.includes("derm") || lower.includes("skin")) return UserCheck;
  return Stethoscope;
}

export default function HospitalInfoView({ onNavigateToBook }) {
  const [info, setInfo] = useState(FALLBACK_INFO);
  const [emergencyContacts, setEmergencyContacts] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      apiRequest("/api/hospital-info")
        .then((res) => (res.ok ? res.json() : null))
        .catch(() => null),
      apiRequest("/api/settings/emergency-contacts")
        .then((res) => (res.ok ? res.json() : null))
        .catch(() => null),
    ])
      .then(([hospitalData, emergencyData]) => {
        if (cancelled) return;
        if (hospitalData && typeof hospitalData === "object") {
          setInfo(formatHospitalInfoForUi(hospitalData));
        }
        if (emergencyData && Array.isArray(emergencyData.contacts)) {
          setEmergencyContacts(emergencyData.contacts);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const departments = Array.isArray(info.departments) && info.departments.length > 0
    ? info.departments
    : FALLBACK_INFO.departments;

  const outpatientHours = Array.isArray(info.outpatient_hours) && info.outpatient_hours.length > 0
    ? info.outpatient_hours
    : FALLBACK_INFO.outpatient_hours;

  const highlights = Array.isArray(info.highlights) ? info.highlights : [];
  const sourceDocs = Array.isArray(info.source_documents) ? info.source_documents : [];

  return (
    <div className="max-w-5xl space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-heading text-lg font-semibold text-foreground">
            Hospital information
          </h2>
          <p className="mt-1 text-sm text-muted">
            {info.has_documents
              ? `Synced from ${sourceDocs.length} Knowledge Base ${sourceDocs.length === 1 ? "PDF" : "PDFs"}`
              : `Location, operating hours, emergency contact, and clinical departments at ${info.hospital_name}`}
          </p>
        </div>

        {info.has_documents && (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-[#2A7B67]/20 bg-[#E6F2EE] px-3 py-1 text-xs font-medium text-[#2A7B67]">
            <Sparkles className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
            Live from Knowledge Base
          </span>
        )}
      </div>

      {/* Main Hospital Contact & Location Card */}
      <div
        className={`grid grid-cols-1 gap-6 rounded-2xl border border-border bg-card p-6 sm:p-8 lg:grid-cols-12 ${
          loading ? "opacity-80 transition-opacity" : ""
        }`}
      >
        <div className="space-y-5 lg:col-span-7">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[#2A7B67] text-white">
              <Building2 className="h-5 w-5" strokeWidth={1.5} aria-hidden="true" />
            </div>
            <div>
              <h3 className="font-heading text-lg font-semibold text-foreground">
                {info.hospital_name}
              </h3>
              {info.tagline && (
                <p className="text-xs text-[#2A7B67]">{info.tagline}</p>
              )}
            </div>
          </div>

          <p className="text-sm leading-relaxed text-text">
            {info.description}
          </p>

          <div className="space-y-3 border-t border-border pt-5 text-sm text-text">
            {info.address && (
              <div className="flex items-start gap-3">
                <MapPin className="mt-0.5 h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} aria-hidden="true" />
                <span>{info.address}</span>
              </div>
            )}

            {info.phone && (
              <div className="flex items-center gap-3">
                <Phone className="h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} aria-hidden="true" />
                <a
                  href={`tel:${info.phone.replace(/\s+/g, "")}`}
                  className="font-mono text-xs font-medium tabular-nums text-foreground hover:underline"
                >
                  {info.phone}
                </a>
              </div>
            )}

            {info.email && (
              <div className="flex items-center gap-3">
                <Mail className="h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} aria-hidden="true" />
                <a
                  href={`mailto:${info.email}`}
                  className="text-xs font-medium text-foreground hover:underline"
                >
                  {info.email}
                </a>
              </div>
            )}

            <div className="flex items-start gap-3">
              <Clock className="mt-0.5 h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} aria-hidden="true" />
              <div className="text-xs">
                <p className="font-medium text-foreground">Outpatient hours</p>
                {outpatientHours.map((line, i) => (
                  <p key={i} className={i === 0 ? "mt-0.5 text-muted" : "text-muted"}>
                    {line}
                  </p>
                ))}
              </div>
            </div>
          </div>

          <div className="pt-1">
            <button
              type="button"
              onClick={onNavigateToBook}
              className="inline-flex h-10 items-center gap-2 rounded-lg bg-[#2A7B67] px-4 text-sm font-medium text-white transition-colors hover:bg-[#216353] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2A7B67]"
            >
              <Calendar className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
              <span>Book appointment</span>
            </button>
          </div>
        </div>

        {/* Emergency Card */}
        <div className="flex flex-col justify-between rounded-xl bg-[#1C352D] p-6 text-white lg:col-span-5">
          <div>
            <span className="inline-flex items-center gap-1.5 rounded-md border border-white/15 bg-white/10 px-2.5 py-1 text-xs font-medium text-[#7ED4BE]">
              <ShieldAlert className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
              {info.emergency_badge || "24/7 Emergency Care"}
            </span>

            <h4 className="mt-4 font-heading text-lg font-medium text-white">
              {info.emergency_title || "Immediate medical assistance"}
            </h4>
            <p className="mt-2 text-xs leading-relaxed text-[#C7D6D0]">
              {info.emergency_description}
            </p>
          </div>

          <div className="mt-8 space-y-2.5 rounded-lg border border-white/10 bg-white/5 p-4">
            <p className="text-xs text-[#9AB3AA]">
              {emergencyContacts.length > 0 ? "Emergency escalation contacts" : "Emergency helpline"}
            </p>
            {emergencyContacts.length > 0 ? (
              <div className="space-y-2">
                {emergencyContacts.map((ec, idx) => (
                  <a
                    key={ec.id || `${ec.label}-${idx}`}
                    href={`tel:${String(ec.phone || "").replace(/[^+\d]/g, "")}`}
                    className="flex items-center justify-between gap-2 rounded-md border border-white/10 bg-white/5 px-2.5 py-1.5 text-xs transition-colors hover:bg-white/10"
                  >
                    <span className="truncate text-[#E6F2EE]">{ec.label}</span>
                    <span className="shrink-0 font-mono font-medium tabular-nums text-white">
                      {ec.phone}
                    </span>
                  </a>
                ))}
              </div>
            ) : (
              <p className="mt-1 font-mono text-lg font-medium tabular-nums text-white">
                {info.emergency_helpline}
              </p>
            )}
          </div>
        </div>
      </div>

      {/* Highlights extracted from uploaded Knowledge Base PDFs */}
      {highlights.length > 0 && (
        <div className="space-y-3">
          <div>
            <h3 className="font-heading text-base font-medium text-foreground">
              Patient guide & facilities
            </h3>
            <p className="text-xs text-muted">
              Key details extracted from uploaded hospital documents
            </p>
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {highlights.map((item, idx) => (
              <div
                key={idx}
                className="rounded-xl border border-border bg-card p-4"
              >
                <p className="text-xs font-semibold text-[#2A7B67]">{item.label}</p>
                <p className="mt-1 text-xs leading-relaxed text-text">{item.value}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Services Section */}
      <div className="space-y-4">
        <div>
          <h3 className="font-heading text-base font-medium text-foreground">
            Clinical departments
          </h3>
          <p className="text-xs text-muted">
            Medical specialties available for consultation
          </p>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {departments.map((srv, idx) => {
            const Icon = departmentIcon(srv.title);
            return (
              <div
                key={idx}
                className="rounded-xl border border-border bg-card p-5"
              >
                <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-border bg-background text-[#2A7B67]">
                  <Icon className="h-[18px] w-[18px]" strokeWidth={1.5} aria-hidden="true" />
                </div>
                <h4 className="mt-3.5 font-heading text-sm font-medium text-foreground">
                  {srv.title}
                </h4>
                <p className="mt-1 text-xs leading-relaxed text-muted">
                  {srv.desc}
                </p>
              </div>
            );
          })}
        </div>
      </div>

      {/* Uploaded Knowledge Base PDFs */}
      {sourceDocs.length > 0 && (
        <div className="space-y-3 rounded-xl border border-border bg-card p-5">
          <div>
            <h3 className="font-heading text-sm font-semibold text-foreground">
              Knowledge Base source documents
            </h3>
            <p className="mt-0.5 text-xs text-muted">
              Hospital information and voice receptionist answers are grounded in these active PDFs
            </p>
          </div>
          <ul className="divide-y divide-border">
            {sourceDocs.map((doc) => (
              <li
                key={doc.doc_id || doc.filename}
                className="flex flex-wrap items-center justify-between gap-3 py-2.5 first:pt-0 last:pb-0"
              >
                <div className="flex min-w-0 items-center gap-3">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-[#E6F2EE] text-[#2A7B67]">
                    <FileText className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
                  </span>
                  <div className="min-w-0">
                    <p className="truncate text-xs font-medium text-foreground">
                      {doc.filename}
                    </p>
                    <p className="truncate text-[11px] text-muted">
                      {doc.category}
                      {doc.page_count ? ` · ${doc.page_count} pages` : ""}
                    </p>
                  </div>
                </div>
                {(doc.formattedDate || doc.upload_date) && (
                  <span className="font-mono text-[11px] tabular-nums text-muted">
                    {doc.formattedDate || doc.upload_date}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

"use client";

import {
  Award,
  CalendarPlus,
  Languages,
  MapPin,
  Stethoscope,
  X,
} from "lucide-react";

export function DoctorDirectoryCard({ popup, onBookDoctor, onDismiss }) {
  if (!popup || !Array.isArray(popup.doctors) || popup.doctors.length === 0) {
    return null;
  }

  const isSingle = popup.scope === "single" || popup.doctors.length === 1;
  const title = popup.title || (isSingle ? popup.doctors[0].name : "Our Doctors & Departments");

  return (
    <div
      role="region"
      aria-label={title}
      className="my-2 overflow-hidden rounded-2xl border border-teal-200 bg-white shadow-md transition-all"
    >
      {/* Popup Header */}
      <div className="flex items-center justify-between gap-2 border-b border-teal-200 bg-teal-50/80 px-4 py-2.5">
        <div className="flex items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-full bg-teal-100 px-2.5 py-0.5 text-[11px] font-semibold text-teal-900">
            <Stethoscope className="h-3.5 w-3.5" aria-hidden="true" />
            {isSingle ? "Doctor Profile" : `${popup.doctors.length} Doctors Available`}
          </span>
          <span className="text-xs font-medium text-[#162420]">{title}</span>
        </div>
        {onDismiss && (
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Close doctor popup"
            className="rounded-md p-1 text-[#5D6E68] transition-colors hover:bg-black/5 hover:text-[#162420]"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        )}
      </div>

      {/* Body */}
      {isSingle ? (
        (() => {
          const doc = popup.doctors[0];
          return (
            <div className="space-y-3 p-4">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h3 className="text-base font-semibold text-[#162420]">{doc.name}</h3>
                  <div className="mt-1 flex flex-wrap items-center gap-1.5">
                    <span className="rounded-full bg-[#2A7B67] px-2.5 py-0.5 text-[11px] font-medium text-white">
                      {doc.specialization || doc.department}
                    </span>
                    {doc.department &&
                      doc.specialization &&
                      doc.department.toLowerCase() !== doc.specialization.toLowerCase() && (
                        <span className="rounded-full bg-[#F2F5F3] px-2 py-0.5 text-[11px] font-medium text-[#5D6E68]">
                          {doc.department}
                        </span>
                      )}
                  </div>
                </div>
                {doc.consultation_fee ? (
                  <span className="rounded-lg border border-teal-200 bg-teal-50 px-2.5 py-1 text-xs font-semibold text-teal-900">
                    ₹{doc.consultation_fee} / visit
                  </span>
                ) : null}
              </div>

              <div className="grid grid-cols-1 gap-2 rounded-xl bg-[#FAFBF9] p-3 text-xs text-[#3C4F49] sm:grid-cols-2">
                {doc.qualification && (
                  <div className="flex items-center gap-1.5">
                    <Award className="h-3.5 w-3.5 shrink-0 text-[#2A7B67]" aria-hidden="true" />
                    <span>
                      {doc.qualification}
                      {doc.experience ? ` • ${doc.experience} yrs exp` : ""}
                    </span>
                  </div>
                )}
                {doc.location && (
                  <div className="flex items-center gap-1.5">
                    <MapPin className="h-3.5 w-3.5 shrink-0 text-[#2A7B67]" aria-hidden="true" />
                    <span>{doc.location}</span>
                  </div>
                )}
                {Array.isArray(doc.languages) && doc.languages.length > 0 && (
                  <div className="flex items-center gap-1.5 sm:col-span-2">
                    <Languages className="h-3.5 w-3.5 shrink-0 text-[#2A7B67]" aria-hidden="true" />
                    <span>Speaks: {doc.languages.join(", ")}</span>
                  </div>
                )}
              </div>

              {doc.bio && (
                <p className="text-xs leading-relaxed text-[#5D6E68]">{doc.bio}</p>
              )}

              <div className="flex justify-end pt-1">
                <button
                  type="button"
                  onClick={() => onBookDoctor(doc)}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-[#2A7B67] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#216353]"
                >
                  <CalendarPlus className="h-3.5 w-3.5" aria-hidden="true" />
                  Book with {doc.name}
                </button>
              </div>
            </div>
          );
        })()
      ) : (
        <div className="grid grid-cols-1 gap-2.5 p-4 sm:grid-cols-2">
          {popup.doctors.map((doc) => (
            <div
              key={doc.doctor_id}
              className="flex flex-col justify-between gap-2 rounded-xl border border-[#E2E7E1] bg-[#FAFBF9] p-3 transition-colors hover:border-[#2A7B67] hover:bg-teal-50/40"
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <p className="text-xs font-semibold text-[#162420]">{doc.name}</p>
                  {doc.consultation_fee ? (
                    <span className="shrink-0 font-mono text-[11px] font-semibold text-teal-800">
                      ₹{doc.consultation_fee}
                    </span>
                  ) : null}
                </div>
                <span className="mt-1 inline-block rounded-full bg-teal-100 px-2 py-0.5 text-[10px] font-semibold text-teal-900">
                  {doc.specialization || doc.department}
                </span>
                {(doc.qualification || doc.experience) && (
                  <p className="mt-1.5 text-[11px] text-[#5D6E68]">
                    {[doc.qualification, doc.experience ? `${doc.experience} yrs` : ""]
                      .filter(Boolean)
                      .join(" • ")}
                  </p>
                )}
                {doc.location && (
                  <p className="mt-0.5 truncate text-[11px] text-[#5D6E68]">
                    {doc.location}
                  </p>
                )}
              </div>

              <button
                type="button"
                onClick={() => onBookDoctor(doc)}
                className="inline-flex w-full items-center justify-center gap-1 rounded-lg border border-[#2A7B67] bg-white px-2.5 py-1.5 text-[11px] font-semibold text-[#2A7B67] transition-colors hover:bg-[#2A7B67] hover:text-white"
              >
                <CalendarPlus className="h-3 w-3" aria-hidden="true" />
                Book Appointment
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

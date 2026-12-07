"use client";

import {
  Calendar,
  CalendarX2,
  CheckCircle2,
  Clock,
  RefreshCw,
  Stethoscope,
  X,
  XCircle,
} from "lucide-react";

const MODE_META = {
  book: {
    title: "Book Appointment",
    badge: "bg-teal-100 text-teal-900",
    border: "border-teal-200",
    headerBg: "bg-teal-50/80",
    accentBtn: "border-[#2A7B67] bg-[#2A7B67] text-white hover:bg-[#216353]",
    hoverCard: "hover:border-[#2A7B67] hover:bg-teal-50/50",
    steps: [
      { key: "doctor", label: "Doctor" },
      { key: "date", label: "Date" },
      { key: "time", label: "Time" },
      { key: "confirm", label: "Confirm" },
    ],
    Icon: Stethoscope,
  },
  reschedule: {
    title: "Reschedule Appointment",
    badge: "bg-amber-100 text-amber-900",
    border: "border-amber-200",
    headerBg: "bg-amber-50/80",
    accentBtn: "border-amber-600 bg-amber-600 text-white hover:bg-amber-700",
    hoverCard: "hover:border-amber-500 hover:bg-amber-50/50",
    steps: [
      { key: "appointment", label: "Appointment" },
      { key: "date", label: "New Date" },
      { key: "time", label: "New Time" },
      { key: "confirm", label: "Confirm" },
    ],
    Icon: RefreshCw,
  },
  cancel: {
    title: "Cancel Appointment",
    badge: "bg-rose-100 text-rose-900",
    border: "border-rose-200",
    headerBg: "bg-rose-50/80",
    accentBtn: "border-rose-600 bg-rose-600 text-white hover:bg-rose-700",
    hoverCard: "hover:border-rose-400 hover:bg-rose-50/50",
    steps: [
      { key: "appointment", label: "Appointment" },
      { key: "confirm", label: "Confirm Cancel" },
    ],
    Icon: CalendarX2,
  },
};

const STAGE_HEADINGS = {
  doctor: "Select a doctor",
  appointment: "Select your appointment",
  date: "Choose your preferred date",
  time: "Pick an available 30-min time slot",
  confirm: "Confirm your details",
};

export function BookingActionCard({
  suggestions,
  onSelect,
  onDismiss,
  showOtherInput,
  setShowOtherInput,
  otherText,
  setOtherText,
  otherInputRef,
  onOtherSubmit,
}) {
  if (!suggestions || !Array.isArray(suggestions.options) || suggestions.options.length === 0) {
    return null;
  }

  const mode = MODE_META[suggestions.mode] ? suggestions.mode : "book";
  const theme = MODE_META[mode];
  const HeaderIcon = theme.Icon;
  const stage = suggestions.stage || "doctor";
  const summary = suggestions.summary || {};
  const activeStepIndex = Math.max(
    0,
    theme.steps.findIndex((s) => s.key === stage),
  );

  const stageTitle =
    mode === "cancel" && stage === "confirm"
      ? "Confirm appointment cancellation"
      : mode === "reschedule" && stage === "confirm"
        ? "Confirm new appointment time"
        : STAGE_HEADINGS[stage] || `Select ${stage}`;

  const gridClass =
    stage === "time"
      ? "grid grid-cols-2 gap-2 sm:grid-cols-4"
      : stage === "date"
        ? "grid grid-cols-2 gap-2 sm:grid-cols-3"
        : stage === "confirm"
          ? "flex flex-wrap gap-2"
          : "grid grid-cols-1 gap-2 sm:grid-cols-2";

  return (
    <div
      role="region"
      aria-label={`${theme.title} — ${stageTitle}`}
      className={`my-2 overflow-hidden rounded-2xl border ${theme.border} bg-white shadow-md transition-all`}
    >
      {/* Popup Card Header */}
      <div className={`flex items-center justify-between gap-2 border-b ${theme.border} ${theme.headerBg} px-4 py-2.5`}>
        <div className="flex items-center gap-2">
          <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${theme.badge}`}>
            <HeaderIcon className="h-3.5 w-3.5" aria-hidden="true" />
            {theme.title}
          </span>
          <span className="text-xs font-medium text-[#162420]">
            {stageTitle}
          </span>
        </div>
        {onDismiss && (
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Close card"
            className="rounded-md p-1 text-[#5D6E68] transition-colors hover:bg-black/5 hover:text-[#162420]"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        )}
      </div>

      {/* Step Progress Bar */}
      <div className="flex items-center gap-1.5 border-b border-border/60 bg-[#FAFBF9] px-4 py-2">
        {theme.steps.map((step, idx) => {
          const done = idx < activeStepIndex;
          const current = idx === activeStepIndex;
          return (
            <div key={step.key} className="flex items-center gap-1.5">
              <span
                className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                  current
                    ? theme.badge
                    : done
                      ? "bg-emerald-50 text-emerald-700"
                      : "text-[#7A8A84]"
                }`}
              >
                {done ? "✓" : idx + 1}. {step.label}
              </span>
              {idx < theme.steps.length - 1 && (
                <span className="text-[10px] text-[#C5CEC9]">→</span>
              )}
            </div>
          );
        })}
      </div>

      {/* Selected Summary Pills */}
      {(summary.doctor || summary.date || summary.time) && (
        <div className="flex flex-wrap items-center gap-2 border-b border-border/60 bg-white px-4 py-2 text-xs">
          {summary.doctor && (
            <span className="inline-flex items-center gap-1 rounded-md bg-[#F2F5F3] px-2 py-1 font-medium text-[#162420]">
              <Stethoscope className="h-3 w-3 text-[#2A7B67]" aria-hidden="true" />
              {summary.doctor}
              {summary.department ? (
                <span className="text-[#2A7B67]">({summary.department})</span>
              ) : null}
            </span>
          )}
          {summary.date && (
            <span className="inline-flex items-center gap-1 rounded-md bg-[#F2F5F3] px-2 py-1 font-medium text-[#162420]">
              <Calendar className="h-3 w-3 text-[#2A7B67]" aria-hidden="true" />
              {summary.date}
            </span>
          )}
          {summary.time && (
            <span className="inline-flex items-center gap-1 rounded-md bg-[#F2F5F3] px-2 py-1 font-medium text-[#162420]">
              <Clock className="h-3 w-3 text-[#2A7B67]" aria-hidden="true" />
              {summary.time}
            </span>
          )}
        </div>
      )}

      {/* Selectable Option Cards */}
      <div className="p-4">
        <div className={gridClass}>
          {suggestions.options.map((opt) => {
            const isSelected = opt.id === suggestions.selected_id;
            const isConfirmYes = stage === "confirm" && opt.value === "yes";
            const isConfirmNo = stage === "confirm" && opt.value === "no";
            const isConfirmChange = stage === "confirm" && opt.value === "change";

            let btnClass = isSelected
              ? theme.accentBtn
              : `border-[#E2E7E1] bg-white text-[#162420] ${theme.hoverCard}`;

            if (stage === "confirm") {
              if (isConfirmYes) {
                btnClass = theme.accentBtn;
              } else if (isConfirmNo) {
                btnClass =
                  mode === "cancel"
                    ? "border-[#2A7B67] bg-teal-50 text-[#162420] hover:bg-teal-100"
                    : "border-rose-200 bg-rose-50/70 text-rose-800 hover:bg-rose-100";
              } else if (isConfirmChange) {
                btnClass = "border-[#D8E0DC] bg-white text-[#162420] hover:bg-[#F4F6F4]";
              }
            }

            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => onSelect(opt)}
                aria-pressed={isSelected}
                aria-label={`${opt.label}${opt.sublabel ? `, ${opt.sublabel}` : ""}`}
                className={`flex items-center gap-2 rounded-xl border px-3 py-2.5 text-left text-xs transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2A7B67] ${btnClass}`}
              >
                {stage === "time" && (
                  <Clock className="h-3.5 w-3.5 shrink-0 opacity-80" aria-hidden="true" />
                )}
                {stage === "date" && (
                  <Calendar className="h-3.5 w-3.5 shrink-0 opacity-80" aria-hidden="true" />
                )}
                {stage === "confirm" && isConfirmYes && (
                  <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                )}
                {stage === "confirm" && isConfirmNo && (
                  <XCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
                )}
                {stage === "confirm" && isConfirmChange && (
                  <RefreshCw className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                )}
                <div className="min-w-0 flex-1">
                  <span className="block truncate font-semibold">{opt.label}</span>
                  {opt.sublabel && (
                    <span
                      className={`block truncate text-[11px] ${
                        (isSelected && stage !== "confirm") || isConfirmYes
                          ? "text-white/85"
                          : "text-[#5D6E68]"
                      }`}
                    >
                      {opt.sublabel}
                    </span>
                  )}
                </div>
              </button>
            );
          })}
        </div>

        {/* Optional "Other" input */}
        {suggestions.allow_other && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-border/50 pt-2.5">
            <span className="text-[11px] text-[#5D6E68]">
              Tap a card above or speak your choice
            </span>
            {!showOtherInput && (
              <button
                type="button"
                onClick={() => {
                  setShowOtherInput(true);
                  setTimeout(() => otherInputRef.current?.focus(), 0);
                }}
                className="rounded-lg border border-dashed border-[#C8D2CD] bg-[#FAFBF9] px-2.5 py-1 text-[11px] font-medium text-[#162420] transition-colors hover:border-[#2A7B67] hover:bg-teal-50/40"
              >
                Other {stage}
              </button>
            )}
          </div>
        )}

        {showOtherInput && (
          <form onSubmit={onOtherSubmit} className="mt-2.5 flex items-center gap-2">
            <input
              ref={otherInputRef}
              type="text"
              value={otherText}
              onChange={(e) => setOtherText(e.target.value)}
              placeholder={`Type preferred ${stage}`}
              aria-label={`Type preferred ${stage}`}
              className="h-9 flex-1 rounded-lg border border-border bg-[#FAFBF9] px-3 text-xs text-foreground focus:border-[#2A7B67] focus:outline-none"
            />
            <button
              type="submit"
              disabled={!otherText.trim()}
              className="h-9 rounded-lg bg-[#2A7B67] px-3.5 text-xs font-medium text-white transition-colors hover:bg-[#216353] disabled:opacity-40"
            >
              Send
            </button>
          </form>
        )}
      </div>
    </div>
  );
}

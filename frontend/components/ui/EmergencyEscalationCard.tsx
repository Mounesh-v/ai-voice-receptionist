"use client";

import { useRef } from "react";
import { PhoneCall, ShieldAlert, X } from "lucide-react";
import { gsap, useGSAP, tactilePressProps } from "@/lib/gsap";

export type EmergencyContactItem = {
  id?: string;
  label: string;
  department?: string;
  phone: string;
  priority?: number;
};

export type EmergencyEscalationPayload = {
  priority?: string;
  message: string;
  contacts: EmergencyContactItem[];
};

export function EmergencyEscalationCard({
  alert,
  onDismiss,
}: {
  alert: EmergencyEscalationPayload;
  onDismiss?: () => void;
}) {
  const cardRef = useRef<HTMLDivElement>(null);
  const isCritical = alert.priority === "critical";

  useGSAP(
    () => {
      if (!cardRef.current) return;
      const mm = gsap.matchMedia();
      mm.add("(prefers-reduced-motion: no-preference)", () => {
        gsap.fromTo(
          cardRef.current,
          { opacity: 0, y: 12 },
          {
            opacity: 1,
            y: 0,
            duration: 0.38,
            ease: "power3.out",
            clearProps: "transform",
          },
        );
      });
      return () => mm.revert();
    },
    { scope: cardRef, dependencies: [alert.message, alert.contacts?.length] },
  );

  return (
    <div
      ref={cardRef}
      role="alert"
      className={`rounded-2xl border p-4 sm:p-5 ${
        isCritical
          ? "border-[#C2594A]/35 bg-[#FDF0EE]"
          : "border-[#D97736]/35 bg-[#FDF1E8]"
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <span
            className={`flex size-9 shrink-0 items-center justify-center rounded-lg ${
              isCritical
                ? "bg-[#C2594A] text-white"
                : "bg-[#D97736] text-white"
            }`}
          >
            <ShieldAlert aria-hidden="true" size={18} strokeWidth={1.75} />
          </span>
          <div>
            <p
              className={`font-heading text-sm font-semibold ${
                isCritical ? "text-[#9A3A2E]" : "text-[#9A4E1C]"
              }`}
            >
              {isCritical
                ? "Emergency Escalation — Immediate Assistance"
                : "Human Receptionist Escalation"}
            </p>
            <p className="mt-0.5 text-xs leading-relaxed text-[#162420]">
              {alert.message}
            </p>
          </div>
        </div>

        {onDismiss && (
          <button
            type="button"
            aria-label="Dismiss emergency alert"
            onClick={onDismiss}
            className="cursor-pointer rounded-md p-1 text-[#5D6E68] hover:bg-black/5 hover:text-[#162420]"
          >
            <X aria-hidden="true" size={16} />
          </button>
        )}
      </div>

      {Array.isArray(alert.contacts) && alert.contacts.length > 0 && (
        <div className="mt-3.5 grid gap-2 sm:grid-cols-2">
          {alert.contacts.map((contact, idx) => {
            const telHref = `tel:${String(contact.phone || "").replace(/[^+\d]/g, "")}`;
            return (
              <a
                key={contact.id || `${contact.label}-${idx}`}
                href={telHref}
                {...tactilePressProps}
                className="flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-[#E2E7E1] bg-white px-3.5 py-2.5 transition-colors hover:border-[#2A7B67] hover:bg-[#E6F2EE]/40"
              >
                <div className="min-w-0">
                  <p className="truncate text-xs font-semibold text-[#162420]">
                    {contact.label}
                  </p>
                  {contact.department && (
                    <p className="truncate text-[11px] text-[#5D6E68]">
                      {contact.department}
                    </p>
                  )}
                </div>
                <span className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-[#2A7B67] px-2.5 py-1 font-mono text-xs font-medium tabular-nums text-white">
                  <PhoneCall aria-hidden="true" size={12} />
                  {contact.phone}
                </span>
              </a>
            );
          })}
        </div>
      )}
    </div>
  );
}

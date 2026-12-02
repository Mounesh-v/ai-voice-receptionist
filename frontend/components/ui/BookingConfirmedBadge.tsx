"use client";

import { useRef } from "react";
import { gsap, useGSAP } from "@/lib/gsap";

type BookingConfirmedBadgeProps = {
  size?: "sm" | "md";
  className?: string;
};

export function BookingConfirmedBadge({
  size = "md",
  className = "",
}: BookingConfirmedBadgeProps) {
  const scopeRef = useRef<HTMLDivElement>(null);
  const ringRef = useRef<HTMLSpanElement>(null);
  const checkRef = useRef<SVGPathElement>(null);

  const outerSize = size === "sm" ? "h-10 w-10" : "h-14 w-14";
  const innerSize = size === "sm" ? "h-7 w-7" : "h-10 w-10";
  const svgSize = size === "sm" ? 16 : 20;

  useGSAP(
    () => {
      const path = checkRef.current;
      const ring = ringRef.current;
      if (!path) return;

      const length = path.getTotalLength();
      const mm = gsap.matchMedia();

      mm.add("(prefers-reduced-motion: reduce)", () => {
        gsap.set(path, { strokeDasharray: length, strokeDashoffset: 0 });
        if (ring) gsap.set(ring, { opacity: 0 });
      });

      mm.add("(prefers-reduced-motion: no-preference)", () => {
        gsap.set(path, { strokeDasharray: length, strokeDashoffset: length });
        gsap.to(path, {
          strokeDashoffset: 0,
          duration: 0.45,
          ease: "power2.out",
          delay: 0.08,
        });

        if (ring) {
          gsap.fromTo(
            ring,
            { scale: 1, opacity: 0.4 },
            {
              scale: 1.25,
              opacity: 0,
              duration: 0.6,
              ease: "power2.out",
              clearProps: "transform",
            },
          );
        }
      });

      return () => mm.revert();
    },
    { scope: scopeRef },
  );

  return (
    <div
      ref={scopeRef}
      className={`relative inline-flex items-center justify-center rounded-full bg-[#E6F2EE] ${outerSize} ${className}`}
    >
      <span
        ref={ringRef}
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 rounded-full border-2 border-[#2A7B67]"
      />
      <span
        className={`relative flex items-center justify-center rounded-full bg-[#2A7B67] text-white ${innerSize}`}
      >
        <svg
          width={svgSize}
          height={svgSize}
          viewBox="0 0 24 24"
          fill="none"
          aria-hidden="true"
        >
          <path
            ref={checkRef}
            d="M5.5 12.5L10 17L18.5 7.5"
            stroke="currentColor"
            strokeWidth="2.4"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </span>
    </div>
  );
}

type BookingSummaryProps = {
  id: string;
  doctor: string;
  department?: string;
  dateTime: string;
  title?: string;
  subtitle?: string;
  compact?: boolean;
};

export function BookingConfirmedSummary({
  id,
  doctor,
  department,
  dateTime,
  title = "Appointment confirmed",
  subtitle = "Your visit is scheduled with City Care Hospital",
  compact = false,
}: BookingSummaryProps) {
  const cardRef = useRef<HTMLDivElement>(null);

  useGSAP(
    () => {
      if (!cardRef.current) return;
      const mm = gsap.matchMedia();
      mm.add("(prefers-reduced-motion: no-preference)", () => {
        gsap.fromTo(
          cardRef.current,
          { opacity: 0, y: 10 },
          {
            opacity: 1,
            y: 0,
            duration: 0.35,
            ease: "power3.out",
            clearProps: "transform",
          },
        );
      });
      return () => mm.revert();
    },
    { scope: cardRef, dependencies: [id] },
  );

  return (
    <div
      ref={cardRef}
      className={`rounded-2xl border border-[#2A7B67]/25 bg-white text-center ${
        compact ? "p-4" : "p-6 sm:p-8"
      }`}
    >
      <BookingConfirmedBadge size={compact ? "sm" : "md"} className="mx-auto" />
      <h3
        className={`mt-3 font-heading font-semibold text-[#162420] ${
          compact ? "text-sm" : "text-lg"
        }`}
      >
        {title}
      </h3>
      <p className="mt-1 text-xs text-[#5D6E68]">{subtitle}</p>

      <div
        className={`mx-auto mt-4 space-y-2 rounded-xl border border-[#E2E7E1] bg-[#F7F8F5] text-left ${
          compact ? "p-3.5" : "max-w-md p-5"
        }`}
      >
        {id && (
          <div className="flex justify-between gap-3 border-b border-[#E2E7E1] pb-2 text-xs">
            <span className="text-[#5D6E68]">Appointment ID</span>
            <span className="font-mono font-medium tabular-nums text-[#162420]">{id}</span>
          </div>
        )}
        <div className="flex justify-between gap-3 border-b border-[#E2E7E1] pb-2 text-xs">
          <span className="text-[#5D6E68]">Physician</span>
          <span className="font-medium text-[#162420]">{doctor}</span>
        </div>
        {department && (
          <div className="flex justify-between gap-3 border-b border-[#E2E7E1] pb-2 text-xs">
            <span className="text-[#5D6E68]">Department</span>
            <span className="font-medium text-[#162420]">{department}</span>
          </div>
        )}
        <div className="flex justify-between gap-3 text-xs">
          <span className="text-[#5D6E68]">Date &amp; Time</span>
          <span className="font-mono font-medium tabular-nums text-[#162420]">
            {dateTime}
          </span>
        </div>
      </div>
    </div>
  );
}

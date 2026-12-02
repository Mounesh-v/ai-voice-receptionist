"use client";

import { useRef } from "react";
import {
  Mic,
  Clock,
  ArrowRight,
  CheckCircle2,
  CalendarCheck,
  Stethoscope,
  HeartPulse,
  UserCheck,
} from "lucide-react";
import { DashboardSkeleton } from "../../components/ui/Skeleton";
import { AnimatedCounter } from "../../components/ui/AnimatedCounter";
import { gsap, useGSAP, tactilePressProps } from "../../lib/gsap";

export default function DashboardView({
  user,
  onNavigate,
  appointments = [],
  doctorsMap = {},
  isLoading = false,
  highlightedAppointmentId = null,
}) {
  const listRef = useRef(null);

  useGSAP(
    () => {
      if (!highlightedAppointmentId || !listRef.current) return;
      const target = listRef.current.querySelector("[data-highlighted-apt='true']");
      if (!target) return;
      const mm = gsap.matchMedia();
      mm.add("(prefers-reduced-motion: no-preference)", () => {
        gsap.fromTo(
          target,
          {
            borderColor: "#2A7B67",
            backgroundColor: "#E6F2EE",
            boxShadow: "0 0 0 3px rgba(42, 123, 103, 0.16)",
          },
          {
            borderColor: "#E2E7E1",
            backgroundColor: "#F7F8F5",
            boxShadow: "0 0 0 0 rgba(42, 123, 103, 0)",
            duration: 1.5,
            ease: "power2.out",
            clearProps: "borderColor,backgroundColor,boxShadow",
          },
        );
      });
      return () => mm.revert();
    },
    { scope: listRef, dependencies: [highlightedAppointmentId] },
  );

  if (isLoading && appointments.length === 0) {
    return <DashboardSkeleton />;
  }

  const firstName = user?.name ? user.name.split(" ")[0] : "Patient";

  const upcomingList = appointments.filter(
    (apt) => apt.status === "scheduled" && new Date(apt.appointment_start) >= new Date(Date.now() - 30 * 60 * 1000)
  );

  const previousList = appointments.filter(
    (apt) =>
      apt.status === "completed" ||
      apt.status === "cancelled" ||
      (apt.status === "scheduled" && new Date(apt.appointment_start) < new Date(Date.now() - 30 * 60 * 1000))
  );

  const formatDateTime = (isoString) => {
    try {
      const d = new Date(isoString);
      const dateStr = d.toLocaleDateString("en-GB", {
        day: "2-digit",
        month: "short",
        year: "numeric",
      });
      const timeStr = d.toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
      });
      return { dateStr, timeStr };
    } catch {
      return { dateStr: isoString, timeStr: "" };
    }
  };

  return (
    <div className="space-y-6">
      {/* Patient Care Overview Header */}
      <div className="flex flex-col justify-between gap-6 rounded-2xl border border-border bg-card p-6 sm:flex-row sm:items-center sm:p-8">
        <div className="max-w-xl">
          <p className="text-xs font-medium text-accent">
            City Care Hospital — Patient Portal
          </p>
          <h2 className="mt-2 text-2xl font-medium tracking-tight text-foreground sm:text-3xl">
            Care overview for {firstName}
          </h2>
          <p className="mt-2 text-sm text-text">
            Speak with the voice receptionist to book or reschedule a visit, or review your upcoming appointments below.
          </p>

          <div className="mt-5 flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={() => onNavigate("receptionist")}
              {...tactilePressProps}
              className="inline-flex h-10 items-center gap-2 rounded-lg bg-[#2A7B67] px-4 text-sm font-medium text-white transition-colors hover:bg-[#216353] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2A7B67]"
            >
              <Mic className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
              <span>Talk to Voice Receptionist</span>
            </button>
            <button
              type="button"
              onClick={() => onNavigate("appointments")}
              className="inline-flex h-10 items-center gap-2 rounded-lg border border-[#E2E7E1] bg-[#F7F8F5] px-4 text-sm font-medium text-[#162420] transition-colors hover:bg-[#EEF1EC] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2A7B67]"
            >
              <span>Manage appointments</span>
              <ArrowRight className="h-4 w-4 text-muted" strokeWidth={1.5} aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* Compact Stat Figures */}
        <div className="grid grid-cols-2 gap-3 sm:w-64">
          <div data-motion="card" className="rounded-xl border border-border bg-background p-4">
            <p className="text-xs text-muted">Upcoming</p>
            <p className="mt-1 font-heading text-2xl font-semibold tabular-nums text-foreground">
              <AnimatedCounter value={upcomingList.length} />
            </p>
          </div>
          <div data-motion="card" className="rounded-xl border border-border bg-background p-4">
            <p className="text-xs text-muted">Past visits</p>
            <p className="mt-1 font-heading text-2xl font-semibold tabular-nums text-foreground">
              <AnimatedCounter value={previousList.length} />
            </p>
          </div>
        </div>
      </div>

      {/* Appointment Sections Grid */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Upcoming Appointments */}
        <div className="rounded-2xl border border-border bg-card p-6">
          <div className="flex items-center justify-between border-b border-border pb-4">
            <div className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-background text-accent">
                <CalendarCheck className="h-[18px] w-[18px]" strokeWidth={1.5} aria-hidden="true" />
              </div>
              <div>
                <h3 className="text-sm font-medium text-foreground">Upcoming appointments</h3>
                <p className="text-xs text-muted tabular-nums">{upcomingList.length} scheduled</p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => onNavigate("appointments")}
              className="text-xs font-medium text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent rounded"
            >
              View all
            </button>
          </div>

          <div ref={listRef} className="mt-4 space-y-3">
            {upcomingList.length > 0 ? (
              upcomingList.slice(0, 3).map((apt) => {
                const doc = doctorsMap[apt.doctor_id] || {};
                const doctorName = doc.name || apt.doctor_id;
                const department = apt.service || doc.specialization || "General Medicine";
                const { dateStr, timeStr } = formatDateTime(apt.appointment_start);
                const isHighlighted = highlightedAppointmentId && apt.appointment_id === highlightedAppointmentId;

                return (
                  <div
                    key={apt.appointment_id}
                    data-highlighted-apt={isHighlighted ? "true" : undefined}
                    className={`flex flex-col justify-between gap-3 rounded-xl border bg-background p-4 sm:flex-row sm:items-center ${
                      isHighlighted ? "border-[#2A7B67]" : "border-border"
                    }`}
                  >
                    <div className="flex items-center gap-3">
                      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-card border border-border text-sm font-medium text-foreground">
                        {doctorName[0]?.toUpperCase() || "D"}
                      </div>
                      <div>
                        <p className="text-xs font-medium text-accent">
                          {department}
                        </p>
                        <h4 className="text-sm font-medium text-foreground">{doctorName}</h4>
                        <p className="mt-0.5 flex items-center gap-1.5 font-mono text-xs tabular-nums text-muted">
                          <Clock className="h-3.5 w-3.5 text-[#D97736]" strokeWidth={1.5} aria-hidden="true" />
                          <span>
                            {dateStr} · {timeStr}
                          </span>
                        </p>
                      </div>
                    </div>

                    <button
                      type="button"
                      onClick={() => onNavigate("appointments")}
                      className="h-8 rounded-lg border border-[#E2E7E1] bg-white px-3 text-xs font-medium text-[#162420] transition-colors hover:bg-[#EEF1EC] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2A7B67]"
                    >
                      Details
                    </button>
                  </div>
                );
              })
            ) : (
              <div className="rounded-xl border border-dashed border-border py-8 text-center">
                <p className="text-sm text-muted">
                  No upcoming appointments scheduled
                </p>
              </div>
            )}
          </div>
        </div>

        {/* Previous Appointments */}
        <div className="rounded-2xl border border-border bg-card p-6">
          <div className="flex items-center justify-between border-b border-border pb-4">
            <div className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-background text-muted">
                <CheckCircle2 className="h-[18px] w-[18px]" strokeWidth={1.5} aria-hidden="true" />
              </div>
              <div>
                <h3 className="text-sm font-medium text-foreground">Previous appointments</h3>
                <p className="text-xs text-muted tabular-nums">{previousList.length} past visits</p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => onNavigate("appointments")}
              className="text-xs font-medium text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent rounded"
            >
              View all
            </button>
          </div>

          <div className="mt-4 space-y-3">
            {previousList.length > 0 ? (
              previousList.slice(0, 3).map((apt) => {
                const doc = doctorsMap[apt.doctor_id] || {};
                const doctorName = doc.name || apt.doctor_id;
                const department = apt.service || doc.specialization || "General Medicine";
                const { dateStr, timeStr } = formatDateTime(apt.appointment_start);

                return (
                  <div
                    key={apt.appointment_id}
                    className="flex flex-col justify-between gap-3 rounded-xl border border-border bg-background p-4 sm:flex-row sm:items-center"
                  >
                    <div className="flex items-center gap-3">
                      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-card border border-border text-sm font-medium text-muted">
                        {doctorName[0]?.toUpperCase() || "D"}
                      </div>
                      <div>
                        <p className="text-xs text-muted">
                          {department}
                        </p>
                        <h4 className="text-sm font-medium text-foreground">{doctorName}</h4>
                        <p className="mt-0.5 flex items-center gap-1.5 font-mono text-xs tabular-nums text-muted">
                          <Clock className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                          <span>
                            {dateStr} · {timeStr}
                          </span>
                        </p>
                      </div>
                    </div>

                    <span
                      className={`inline-flex items-center rounded-full px-2.5 py-1 text-xs font-medium ${
                        apt.status === "cancelled"
                          ? "bg-[#FBECE9] text-[#C2594A]"
                          : "bg-[#E6F2EE] text-[#2A7B67]"
                      }`}
                    >
                      {apt.status === "cancelled" ? "Cancelled" : "Completed"}
                    </span>
                  </div>
                );
              })
            ) : (
              <div className="rounded-xl border border-dashed border-border py-8 text-center text-sm text-muted">
                No past appointment history
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Hospital Departments Grid */}
      <div className="rounded-2xl border border-border bg-card p-6">
        <h3 className="text-sm font-medium text-foreground">Clinical departments</h3>
        <p className="mt-0.5 text-xs text-muted">Available specialties at City Care Hospital</p>

        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          {[
            { name: "General Medicine", icon: Stethoscope },
            { name: "Cardiology", icon: HeartPulse },
            { name: "Dermatology", icon: UserCheck },
            { name: "Pediatrics", icon: Stethoscope },
            { name: "Orthopedics", icon: Stethoscope },
            { name: "Neurology", icon: Stethoscope },
          ].map((item, idx) => {
            const Icon = item.icon;
            return (
              <div
                key={idx}
                className="flex flex-col items-center rounded-xl border border-border bg-background p-4 text-center"
              >
                <div className="flex h-10 w-10 items-center justify-center rounded-lg border border-border bg-card text-accent">
                  <Icon className="h-[18px] w-[18px]" strokeWidth={1.5} aria-hidden="true" />
                </div>
                <span className="mt-2.5 text-xs font-medium text-foreground">{item.name}</span>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

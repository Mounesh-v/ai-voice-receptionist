"use client";

import { useEffect, useRef, useState } from "react";
import {
  Calendar,
  Clock,
  User,
  CheckCircle,
  XCircle,
  AlertCircle,
  RotateCcw,
  Loader2,
} from "lucide-react";
import { apiRequest, parseApiError } from "../../lib/api";
import { TableSkeleton } from "../../components/ui/Skeleton";
import { gsap, useGSAP } from "../../lib/gsap";
import { toast } from "sonner";

export default function MyAppointmentsView({
  appointments = [],
  doctorsMap = {},
  onRefresh,
  onNavigateToBook,
  isLoading = false,
  highlightedAppointmentId = null,
}) {
  const tableRef = useRef(null);

  useGSAP(
    () => {
      if (!highlightedAppointmentId || !tableRef.current) return;
      const row = tableRef.current.querySelector("[data-highlighted-apt='true']");
      if (!row) return;
      const mm = gsap.matchMedia();
      mm.add("(prefers-reduced-motion: no-preference)", () => {
        gsap.fromTo(
          row,
          {
            backgroundColor: "#E6F2EE",
            boxShadow: "inset 3px 0 0 0 #2A7B67",
          },
          {
            backgroundColor: "#FFFFFF",
            boxShadow: "inset 0 0 0 0 #2A7B67",
            duration: 1.5,
            ease: "power2.out",
            clearProps: "backgroundColor,boxShadow",
          },
        );
      });
      return () => mm.revert();
    },
    { scope: tableRef, dependencies: [highlightedAppointmentId, appointments.length] },
  );
  const getTodayIstIso = () => {
    const now = new Date();
    const ist = new Date(now.getTime() + (now.getTimezoneOffset() + 330) * 60 * 1000);
    const y = ist.getFullYear();
    const m = String(ist.getMonth() + 1).padStart(2, "0");
    const d = String(ist.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
  };
  const todayIst = getTodayIstIso();

  const [activeTab, setActiveTab] = useState("upcoming"); // "upcoming" | "history"
  const [rescheduleApt, setRescheduleApt] = useState(null);
  const [newDate, setNewDate] = useState(() => getTodayIstIso());
  const [newSlotStart, setNewSlotStart] = useState("");
  const [rescheduleSlots, setRescheduleSlots] = useState([]);
  const [loadingRescheduleSlots, setLoadingRescheduleSlots] = useState(false);
  const [actionLoading, setActionLoading] = useState(false);
  const [actionFeedback, setActionFeedback] = useState(null);

  const format30MinRange = (isoString) => {
    try {
      const start = new Date(isoString);
      const end = new Date(start.getTime() + 30 * 60 * 1000);
      const s = start.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      const e = end.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      return `${s} – ${e}`;
    } catch {
      return isoString;
    }
  };

  useEffect(() => {
    if (!rescheduleApt || !newDate) return;
    let cancelled = false;

    async function loadSlots() {
      setLoadingRescheduleSlots(true);
      try {
        const docId = rescheduleApt.doctor_id || "";
        const res = await apiRequest(
          `/api/appointments/availability?doctor_id=${encodeURIComponent(
            docId
          )}&appointment_date=${newDate}&timezone_offset=%2B05:30`
        );
        const nowMs = Date.now();
        let futureAvail = [];
        if (res.ok) {
          const data = await res.json();
          futureAvail = (data?.slots || []).filter(
            (s) => s.available && new Date(s.start).getTime() > nowMs
          );
        } else {
          const all30 = [
            "09:00", "09:30", "10:00", "10:30", "11:00", "11:30",
            "12:00", "12:30", "13:00", "13:30", "14:00", "14:30",
            "15:00", "15:30", "16:00", "16:30",
          ];
          futureAvail = all30
            .map((t) => ({ start: `${newDate}T${t}:00+05:30`, available: true }))
            .filter((s) => new Date(s.start).getTime() > nowMs);
        }
        if (!cancelled) {
          setRescheduleSlots(futureAvail);
          setNewSlotStart(futureAvail[0]?.start || "");
        }
      } catch {
        if (!cancelled) {
          setRescheduleSlots([]);
          setNewSlotStart("");
        }
      } finally {
        if (!cancelled) setLoadingRescheduleSlots(false);
      }
    }

    loadSlots();
    return () => {
      cancelled = true;
    };
  }, [rescheduleApt, newDate]);

  if (isLoading && appointments.length === 0) {
    return <TableSkeleton rows={5} showAvatar={true} />;
  }

  // Filter into Upcoming vs History
  const upcomingList = appointments.filter(
    (apt) => apt.status === "scheduled" && new Date(apt.appointment_start) >= new Date(Date.now() - 30 * 60 * 1000)
  );

  const historyList = appointments.filter(
    (apt) =>
      apt.status === "completed" ||
      apt.status === "cancelled" ||
      (apt.status === "scheduled" && new Date(apt.appointment_start) < new Date(Date.now() - 30 * 60 * 1000))
  );

  const displayedList = activeTab === "upcoming" ? upcomingList : historyList;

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

  const handleCancelAppointment = async (aptId) => {
    if (!confirm("Are you sure you want to cancel this appointment?")) return;

    setActionLoading(true);
    setActionFeedback(null);
    try {
      const res = await apiRequest(`/api/appointments/${aptId}/cancel`, {
        method: "PATCH",
      });

      if (!res.ok) {
        throw new Error(await parseApiError(res));
      }

      setActionFeedback({
        type: "success",
        text: "Appointment cancelled successfully.",
      });
      toast.success("Appointment cancelled", { id: `cancel-apt-${aptId}` });
      if (onRefresh) onRefresh();
    } catch (err) {
      const msg = err.message || "Failed to cancel appointment.";
      setActionFeedback({
        type: "error",
        text: msg,
      });
      toast.error(msg, { id: `cancel-apt-error-${aptId}` });
    } finally {
      setActionLoading(false);
    }
  };

  const handleRescheduleSubmit = async (e) => {
    e.preventDefault();
    if (!rescheduleApt || !newSlotStart) return;

    const combinedStart = new Date(newSlotStart);
    if (combinedStart.getTime() <= Date.now()) {
      const msg = "Selected time slot has already passed. Please choose an upcoming 30-minute slot.";
      setActionFeedback({ type: "error", text: msg });
      toast.error(msg, { id: "reschedule-apt-error" });
      return;
    }

    setActionLoading(true);
    setActionFeedback(null);

    try {
      const res = await apiRequest(`/api/appointments/${rescheduleApt.appointment_id}/reschedule`, {
        method: "PATCH",
        body: JSON.stringify({
          new_start: combinedStart.toISOString(),
        }),
      });

      if (!res.ok) {
        throw new Error(await parseApiError(res));
      }

      setActionFeedback({
        type: "success",
        text: "Appointment rescheduled successfully!",
      });
      toast.success(`Appointment rescheduled to ${newDate} (${format30MinRange(newSlotStart)})`, {
        id: `reschedule-apt-${rescheduleApt.appointment_id}`,
      });
      setRescheduleApt(null);
      if (onRefresh) onRefresh();
    } catch (err) {
      const msg = err.message || "Failed to reschedule appointment.";
      setActionFeedback({
        type: "error",
        text: msg,
      });
      toast.error(msg, { id: "reschedule-apt-error" });
    } finally {
      setActionLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h2 className="text-lg font-medium text-foreground">My appointments</h2>
          <p className="mt-1 text-sm text-muted">
            Upcoming consultations, visit history, rescheduling, and cancellations
          </p>
        </div>
      </div>

      {actionFeedback && (
        <div
          role="status"
          className={`flex items-center gap-2 rounded-lg border p-3 text-xs font-medium ${
            actionFeedback.type === "success"
              ? "border-[#2A7B67]/20 bg-[#E6F2EE] text-[#2A7B67]"
              : "border-[#C2594A]/20 bg-[#FBECE9] text-[#C2594A]"
          }`}
        >
          {actionFeedback.type === "success" ? (
            <CheckCircle className="h-4 w-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
          ) : (
            <AlertCircle className="h-4 w-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
          )}
          <span>{actionFeedback.text}</span>
        </div>
      )}

      {/* Tabs */}
      <div className="flex items-center gap-2 border-b border-border pb-3">
        <button
          type="button"
          onClick={() => setActiveTab("upcoming")}
          className={`h-9 rounded-lg px-4 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
            activeTab === "upcoming"
              ? "bg-accent text-white"
              : "bg-card border border-border text-text hover:bg-surface-raised"
          }`}
        >
          Upcoming ({upcomingList.length})
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("history")}
          className={`h-9 rounded-lg px-4 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
            activeTab === "history"
              ? "bg-accent text-white"
              : "bg-card border border-border text-text hover:bg-surface-raised"
          }`}
        >
          History ({historyList.length})
        </button>
      </div>

      {/* Appointments Table Card */}
      <div ref={tableRef} className="overflow-hidden rounded-2xl border border-border bg-card">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-border bg-background text-xs font-medium text-muted">
                <th className="px-6 py-3.5">Doctor / Specialization</th>
                <th className="px-6 py-3.5">Date & time</th>
                <th className="px-6 py-3.5">Status</th>
                <th className="px-6 py-3.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border text-xs">
              {displayedList.length > 0 ? (
                displayedList.map((apt) => {
                  const docInfo = doctorsMap[apt.doctor_id] || {};
                  const doctorName = docInfo.name || apt.doctor_id;
                  const department = apt.service || docInfo.specialization || "General Medicine";
                  const { dateStr, timeStr } = formatDateTime(apt.appointment_start);
                  const isHighlighted = highlightedAppointmentId && apt.appointment_id === highlightedAppointmentId;

                  return (
                    <tr
                      key={apt.appointment_id}
                      data-highlighted-apt={isHighlighted ? "true" : undefined}
                      className={`transition-colors hover:bg-background/60 ${
                        isHighlighted ? "bg-[#E6F2EE]" : ""
                      }`}
                    >
                      <td className="px-6 py-4">
                        <div className="flex items-center gap-3">
                          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-border bg-background text-xs font-medium text-foreground">
                            {doctorName[0]?.toUpperCase() || "D"}
                          </div>
                          <div>
                            <p className="font-medium text-foreground">{doctorName}</p>
                            <p className="text-xs text-muted">{department}</p>
                          </div>
                        </div>
                      </td>

                      <td className="px-6 py-4 font-mono tabular-nums">
                        <p className="font-medium text-foreground">{dateStr}</p>
                        <p className="text-muted">{timeStr}</p>
                      </td>

                      <td className="px-6 py-4">
                        <span
                          className={`inline-flex items-center rounded-md border px-2.5 py-0.5 text-xs font-medium ${
                            apt.status === "scheduled"
                              ? "border-[#D97736]/25 bg-[#FDF1E8] text-[#D97736]"
                              : apt.status === "completed"
                              ? "border-[#2A7B67]/20 bg-[#E6F2EE] text-[#2A7B67]"
                              : "border-[#C2594A]/20 bg-[#FBECE9] text-[#C2594A]"
                          }`}
                        >
                          {apt.status === "scheduled" ? "Upcoming" : apt.status}
                        </span>
                      </td>

                      <td className="space-x-3 px-6 py-4 text-right">
                        {activeTab === "upcoming" ? (
                          <>
                            <button
                              type="button"
                              disabled={actionLoading}
                              onClick={() => {
                                setRescheduleApt(apt);
                                const d = new Date(apt.appointment_start);
                                setNewDate(d.toISOString().split("T")[0]);
                              }}
                              className="font-medium text-accent hover:underline disabled:opacity-40"
                            >
                              Reschedule
                            </button>
                            <button
                              type="button"
                              disabled={actionLoading}
                              onClick={() => handleCancelAppointment(apt.appointment_id)}
                              className="font-medium text-[#C2594A] hover:underline disabled:opacity-40"
                            >
                              Cancel
                            </button>
                          </>
                        ) : (
                          <span className="text-muted">Archived</span>
                        )}
                      </td>
                    </tr>
                  );
                })
              ) : (
                <tr>
                  <td colSpan={4} className="py-12 text-center text-sm text-muted">
                    No {activeTab === "upcoming" ? "upcoming" : "past"} appointments
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Reschedule Modal */}
      {rescheduleApt && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-primary/40 p-4">
          <div className="w-full max-w-md rounded-2xl border border-border bg-card p-6 shadow-lg">
            <h3 className="text-base font-medium text-foreground">
              Reschedule appointment
            </h3>
            <p className="mt-1 text-xs text-muted">
              Select a new date and time
            </p>

            <form onSubmit={handleRescheduleSubmit} className="mt-4 space-y-4">
              <label className="block">
                <span className="block text-xs font-medium text-text">New date</span>
                <input
                  type="date"
                  value={newDate}
                  min={todayIst}
                  onChange={(e) => setNewDate(e.target.value)}
                  className="mt-1.5 h-10 w-full rounded-lg border border-border bg-background px-3.5 font-mono text-xs tabular-nums text-foreground focus:border-accent focus:outline-none"
                />
              </label>

              <label className="block">
                <span className="block text-xs font-medium text-text">New 30-min time slot</span>
                {loadingRescheduleSlots ? (
                  <div className="mt-1.5 flex h-10 items-center gap-2 rounded-lg border border-border bg-background px-3.5 text-xs text-muted">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                    <span>Checking available slots…</span>
                  </div>
                ) : rescheduleSlots.length > 0 ? (
                  <select
                    value={newSlotStart}
                    onChange={(e) => setNewSlotStart(e.target.value)}
                    className="mt-1.5 h-10 w-full rounded-lg border border-border bg-background px-3.5 font-mono text-xs tabular-nums text-foreground focus:border-accent focus:outline-none"
                  >
                    {rescheduleSlots.map((slot) => (
                      <option key={slot.start} value={slot.start}>
                        {format30MinRange(slot.start)}
                      </option>
                    ))}
                  </select>
                ) : (
                  <div className="mt-1.5 rounded-lg border border-dashed border-border bg-background px-3.5 py-2.5 text-xs text-muted">
                    No upcoming 30-minute slots left on this date. Please choose another date.
                  </div>
                )}
              </label>

              <div className="mt-6 flex justify-end gap-2.5">
                <button
                  type="button"
                  onClick={() => setRescheduleApt(null)}
                  className="h-9 rounded-lg border border-border bg-card px-4 text-xs font-medium text-text transition-colors hover:bg-surface-raised"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={actionLoading || loadingRescheduleSlots || !newSlotStart}
                  className="flex h-9 items-center gap-1.5 rounded-lg bg-accent px-4 text-xs font-medium text-white transition-colors hover:bg-[#09565e] disabled:opacity-50"
                >
                  {actionLoading ? (
                    <>
                      <Loader2 className="h-3.5 w-3.5 animate-spin" strokeWidth={1.5} aria-hidden="true" />
                      <span>Saving</span>
                    </>
                  ) : (
                    <span>Save changes</span>
                  )}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

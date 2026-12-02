"use client";

import { useState, useEffect } from "react";
import {
  Clock,
  CheckCircle,
  AlertCircle,
  Loader2,
} from "lucide-react";
import { apiRequest, parseApiError } from "../../lib/api";
import { toast } from "sonner";

export default function BookAppointmentView({ user, onBookingSuccess }) {
  const departments = [
    "General Physician",
    "Cardiology",
    "Dermatology",
    "Pediatrics",
    "Orthopedics",
    "Neurology",
  ];

  const [selectedDept, setSelectedDept] = useState("General Physician");
  const [allDoctors, setAllDoctors] = useState([]);
  const [filteredDoctors, setFilteredDoctors] = useState([]);
  const [selectedDoctorId, setSelectedDoctorId] = useState("");
  const [selectedDate, setSelectedDate] = useState(() => {
    const today = new Date();
    // Default to tomorrow or today
    return today.toISOString().split("T")[0];
  });

  const [availableSlots, setAvailableSlots] = useState([]);
  const [selectedSlotTime, setSelectedSlotTime] = useState("");
  const [loadingSlots, setLoadingSlots] = useState(false);
  const [reason, setReason] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [bookedDetails, setBookedDetails] = useState(null);

  // 1. Load all doctors on mount
  useEffect(() => {
    async function fetchDoctors() {
      try {
        const res = await apiRequest("/api/doctors");
        if (res.ok) {
          const data = await res.json();
          const list = data?.doctors || [];
          setAllDoctors(list);
        }
      } catch (err) {
        console.error("Failed to fetch doctors:", err);
      }
    }
    fetchDoctors();
  }, []);

  // 2. Filter doctors when selected department changes
  useEffect(() => {
    const matches = allDoctors.filter(
      (d) =>
        d.specialization?.toLowerCase() === selectedDept.toLowerCase() ||
        (selectedDept === "General Physician" && d.specialization?.toLowerCase().includes("general"))
    );
    const docs = matches.length > 0 ? matches : allDoctors;
    setFilteredDoctors(docs);

    if (docs.length > 0) {
      setSelectedDoctorId(docs[0].doctor_id);
    } else {
      setSelectedDoctorId("");
    }
  }, [selectedDept, allDoctors]);

  // 3. Fetch availability slots when doctor or date changes
  useEffect(() => {
    if (!selectedDoctorId || !selectedDate) return;

    async function fetchAvailability() {
      setLoadingSlots(true);
      setErrorMessage("");
      try {
        const res = await apiRequest(
          `/api/appointments/availability?doctor_id=${encodeURIComponent(
            selectedDoctorId
          )}&appointment_date=${selectedDate}&timezone_offset=%2B05:30`
        );

        if (res.ok) {
          const data = await res.json();
          const slots = data?.slots || [];
          setAvailableSlots(slots);

          // Select first available slot
          const firstAvailable = slots.find((s) => s.available);
          if (firstAvailable) {
            setSelectedSlotTime(firstAvailable.start);
          } else {
            setSelectedSlotTime("");
          }
        } else {
          // Generate fallback default working slots for UI
          generateFallbackSlots();
        }
      } catch {
        generateFallbackSlots();
      } finally {
        setLoadingSlots(false);
      }
    }

    function generateFallbackSlots() {
      const times = [
        "09:00", "09:30", "10:00", "10:30", "11:00", "11:30",
        "14:00", "14:30", "15:00", "15:30", "16:00", "16:30"
      ];
      const fallback = times.map((t) => {
        const startIso = `${selectedDate}T${t}:00+05:30`;
        return { start: startIso, available: true };
      });
      setAvailableSlots(fallback);
      setSelectedSlotTime(fallback[2]?.start || fallback[0]?.start);
    }

    fetchAvailability();
  }, [selectedDoctorId, selectedDate]);

  // Format ISO start time to readable display "10:00 AM"
  const formatSlotLabel = (isoString) => {
    try {
      const d = new Date(isoString);
      return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    } catch {
      return isoString;
    }
  };

  const handleBooking = async (e) => {
    e.preventDefault();
    if (!selectedDoctorId) {
      setErrorMessage("Please select a doctor.");
      return;
    }
    if (!selectedSlotTime) {
      setErrorMessage("Please select an available time slot.");
      return;
    }

    setSubmitting(true);
    setErrorMessage("");

    const currentDoc = allDoctors.find((d) => d.doctor_id === selectedDoctorId);
    const doctorName = currentDoc ? currentDoc.name : "Hospital Physician";

    try {
      const res = await apiRequest("/api/appointments", {
        method: "POST",
        body: JSON.stringify({
          doctor_id: selectedDoctorId,
          service: selectedDept,
          appointment_start: new Date(selectedSlotTime).toISOString(),
          reason: reason || `Consultation with ${doctorName}`,
        }),
      });

      if (!res.ok) {
        const errText = await parseApiError(res);
        throw new Error(errText);
      }

      const data = await res.json();
      const timeLabel = formatSlotLabel(selectedSlotTime);
      setBookedDetails({
        id: data.appointment_id || "APT-" + Math.floor(1000 + Math.random() * 9000),
        doctor: doctorName,
        department: selectedDept,
        date: selectedDate,
        time: timeLabel,
      });
      toast.success(
        `Appointment booked with ${doctorName} (${selectedDept}) for ${selectedDate} at ${timeLabel}`,
        { id: "book-appointment-success" },
      );

      if (onBookingSuccess) {
        onBookingSuccess();
      }
    } catch (err) {
      const msg = err.message || "Selected time slot is no longer available";
      setErrorMessage(msg);
      toast.error(msg, { id: "book-appointment-error" });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="max-w-4xl space-y-6">
      <div>
        <h2 className="text-lg font-medium text-foreground">Book appointment</h2>
        <p className="mt-1 text-sm text-muted">
          Choose a department, physician, date, and available time slot
        </p>
      </div>

      {bookedDetails ? (
        <div className="rounded-2xl border border-[#2A7B67]/20 bg-white p-8 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-[#E6F2EE] text-[#2A7B67]">
            <CheckCircle className="h-6 w-6" strokeWidth={1.5} aria-hidden="true" />
          </div>
          <h3 className="mt-4 text-lg font-medium text-foreground">
            Appointment confirmed
          </h3>
          <p className="mt-1 text-sm text-muted">
            Your visit is scheduled with City Care Hospital
          </p>

          <div className="mx-auto mt-6 max-w-md space-y-2.5 rounded-xl border border-border bg-background p-5 text-left">
            <div className="flex justify-between border-b border-border pb-2 text-xs">
              <span className="text-muted">Booking ID</span>
              <span className="font-mono font-medium text-foreground">{bookedDetails.id}</span>
            </div>
            <div className="flex justify-between border-b border-border pb-2 text-xs">
              <span className="text-muted">Physician</span>
              <span className="font-medium text-foreground">{bookedDetails.doctor}</span>
            </div>
            <div className="flex justify-between border-b border-border pb-2 text-xs">
              <span className="text-muted">Department</span>
              <span className="font-medium text-foreground">{bookedDetails.department}</span>
            </div>
            <div className="flex justify-between text-xs">
              <span className="text-muted">Scheduled for</span>
              <span className="font-mono font-medium tabular-nums text-accent">
                {bookedDetails.date} · {bookedDetails.time}
              </span>
            </div>
          </div>

          <div className="mt-6 flex justify-center">
            <button
              type="button"
              onClick={() => {
                setBookedDetails(null);
                setReason("");
              }}
              className="h-10 rounded-lg bg-accent px-5 text-sm font-medium text-white transition-colors hover:bg-[#09565e] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              Book another appointment
            </button>
          </div>
        </div>
      ) : (
        <form
          onSubmit={handleBooking}
          className="grid grid-cols-1 gap-6 rounded-2xl border border-border bg-card p-6 sm:p-8 lg:grid-cols-12"
        >
          {/* Left Fields */}
          <div className="space-y-5 lg:col-span-6">
            <label className="block">
              <span className="block text-xs font-medium text-text">Department</span>
              <select
                value={selectedDept}
                onChange={(e) => setSelectedDept(e.target.value)}
                className="mt-1.5 h-10 w-full rounded-lg border border-border bg-background px-3.5 text-sm text-foreground transition-colors focus:border-accent focus:bg-card focus:outline-none"
              >
                {departments.map((dept) => (
                  <option key={dept} value={dept}>
                    {dept}
                  </option>
                ))}
              </select>
            </label>

            <label className="block">
              <span className="block text-xs font-medium text-text">Doctor</span>
              <select
                value={selectedDoctorId}
                onChange={(e) => setSelectedDoctorId(e.target.value)}
                className="mt-1.5 h-10 w-full rounded-lg border border-border bg-background px-3.5 text-sm text-foreground transition-colors focus:border-accent focus:bg-card focus:outline-none"
              >
                {filteredDoctors.map((doc) => (
                  <option key={doc.doctor_id} value={doc.doctor_id}>
                    {doc.name} {doc.specialization ? `(${doc.specialization})` : ""}
                  </option>
                ))}
              </select>
            </label>

            <label className="block">
              <span className="block text-xs font-medium text-text">Date</span>
              <input
                type="date"
                value={selectedDate}
                min={new Date().toISOString().split("T")[0]}
                onChange={(e) => setSelectedDate(e.target.value)}
                className="mt-1.5 h-10 w-full rounded-lg border border-border bg-background px-3.5 font-mono text-sm tabular-nums text-foreground transition-colors focus:border-accent focus:bg-card focus:outline-none"
              />
            </label>

            <label className="block">
              <span className="block text-xs font-medium text-text">Reason (optional)</span>
              <textarea
                rows={3}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="Briefly describe your reason for visiting"
                className="mt-1.5 w-full rounded-lg border border-border bg-background px-3.5 py-2.5 text-sm text-foreground transition-colors focus:border-accent focus:bg-card focus:outline-none"
              />
            </label>
          </div>

          {/* Right Slots Grid */}
          <div className="flex flex-col justify-between space-y-6 lg:col-span-6">
            <div>
              <div className="flex items-center justify-between">
                <span className="block text-xs font-medium text-text">
                  Available time slots
                </span>
                {loadingSlots && (
                  <span className="flex items-center gap-1.5 text-xs text-accent">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" strokeWidth={1.5} aria-hidden="true" />
                    Checking slots
                  </span>
                )}
              </div>
              <p className="mt-0.5 font-mono text-xs tabular-nums text-muted">
                {selectedDate}
              </p>

              <div className="mt-4 grid max-h-64 grid-cols-2 gap-2.5 overflow-y-auto p-0.5 sm:grid-cols-3">
                {availableSlots.length > 0 ? (
                  availableSlots.map((slot) => {
                    const isSelected = selectedSlotTime === slot.start;
                    const label = formatSlotLabel(slot.start);
                    return (
                      <button
                        key={slot.start}
                        type="button"
                        disabled={!slot.available}
                        onClick={() => setSelectedSlotTime(slot.start)}
                        className={`flex h-10 items-center justify-center gap-1.5 rounded-lg border font-mono text-xs font-medium tabular-nums transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                          !slot.available
                            ? "cursor-not-allowed border-border bg-surface-raised text-muted opacity-60"
                            : isSelected
                            ? "border-accent bg-accent text-white"
                            : "border-border bg-card text-foreground hover:border-accent hover:bg-background"
                        }`}
                      >
                        <Clock className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
                        <span>{label}</span>
                      </button>
                    );
                  })
                ) : (
                  <div className="col-span-3 rounded-xl border border-dashed border-border py-8 text-center text-xs text-muted">
                    No available time slots on this date
                  </div>
                )}
              </div>
            </div>

            {errorMessage && (
              <div
                role="alert"
                className="flex items-center gap-2 rounded-lg border border-[#C2594A]/20 bg-[#FBECE9] p-3 text-xs text-[#C2594A]"
              >
                <AlertCircle className="h-4 w-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
                <span>{errorMessage}</span>
              </div>
            )}

            <button
              type="submit"
              disabled={submitting || !selectedSlotTime}
              className="flex h-11 w-full items-center justify-center gap-2 rounded-lg bg-accent text-sm font-medium text-white transition-colors hover:bg-[#09565e] disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              {submitting ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" strokeWidth={1.5} aria-hidden="true" />
                  <span>Reserving appointment</span>
                </>
              ) : (
                <span>Confirm booking</span>
              )}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}

import { ClipboardList, X } from "lucide-react";
import type { Appointment } from "@/types/appointment";

type AppointmentDetailsDialogProps = {
  appointment: Appointment;
  onClose: () => void;
};

export function AppointmentDetailsDialog({
  appointment,
  onClose,
}: AppointmentDetailsDialogProps) {
  return (
    <div className="fixed inset-0 z-[70] flex items-center justify-center overflow-y-auto p-4">
      <button
        aria-label="Close appointment details"
        className="fixed inset-0 bg-primary/40"
        onClick={onClose}
        type="button"
      />
      <section
        aria-labelledby="appointment-details-title"
        aria-modal="true"
        className="relative z-10 my-auto w-full max-w-xl rounded-lg border border-border bg-card p-6 shadow-sm"
        role="dialog"
      >
        <div className="flex items-start justify-between gap-4 border-b border-border pb-4">
          <div>
            <p className="font-mono text-xs font-medium text-muted">
              {appointment.id}
            </p>
            <h2
              className="mt-1 text-xl font-semibold text-primary"
              id="appointment-details-title"
            >
              Appointment details
            </h2>
          </div>
          <button
            aria-label="Close appointment details"
            className="rounded-md p-1.5 text-muted transition-colors hover:bg-background hover:text-text"
            onClick={onClose}
            type="button"
          >
            <X aria-hidden="true" size={19} />
          </button>
        </div>

        <dl className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Detail label="Patient name" value={appointment.patientName} />
          <Detail label="Patient ID" value={appointment.patientId} />
          <Detail label="Doctor" value={appointment.doctorName} />
          <Detail label="Department" value={appointment.department} />
          <Detail label="Date" value={appointment.date} />
          <Detail label="Time" value={appointment.time} />
          <Detail label="Appointment type" value={appointment.appointmentType} />
          <Detail label="Status" value={appointment.status} />
          <div className="sm:col-span-2">
            <dt className="text-xs font-medium text-muted">Reason for visit</dt>
            <dd className="mt-1 text-sm text-text">{appointment.reason}</dd>
          </div>
        </dl>

        {appointment.intakeSummary && (
          <div className="mt-5 rounded-lg border border-teal-200 bg-teal-50/60 p-4">
            <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-teal-800">
              <ClipboardList aria-hidden="true" size={15} />
              <span>AI Pre-Visit Intake Summary</span>
            </div>
            {appointment.intakeSummary.summaryLine && (
              <p className="mt-2 text-sm text-text">
                {appointment.intakeSummary.summaryLine}
              </p>
            )}
            {appointment.intakeSummary.symptoms.length > 0 && (
              <div className="mt-3 flex flex-wrap gap-1.5">
                {appointment.intakeSummary.symptoms.map((sym) => (
                  <span
                    className="rounded-full bg-teal-100 px-2.5 py-0.5 text-xs font-medium text-teal-900"
                    key={sym}
                  >
                    {sym}
                  </span>
                ))}
              </div>
            )}
            {appointment.intakeSummary.patientNotes.length > 0 && (
              <ul className="mt-3 list-disc space-y-1 pl-4 text-xs text-muted">
                {appointment.intakeSummary.patientNotes.map((note, idx) => (
                  <li key={idx}>{note}</li>
                ))}
              </ul>
            )}
          </div>
        )}

        <div className="mt-6 flex justify-end border-t border-border pt-4">
          <button
            className="h-9 rounded-md border border-border px-4 text-sm font-medium text-text transition-colors hover:bg-background"
            onClick={onClose}
            type="button"
          >
            Close
          </button>
        </div>
      </section>
    </div>
  );
}

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs font-medium text-muted">{label}</dt>
      <dd className="mt-1 text-sm font-medium text-text">{value}</dd>
    </div>
  );
}

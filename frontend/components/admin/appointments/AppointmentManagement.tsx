"use client";

import { useEffect, useMemo, useState } from "react";
import { CalendarPlus, ChevronRight, House } from "lucide-react";
import Link from "next/link";
import { api } from "@/lib/api";
import {
  mapAppointment,
  mapAppointments,
  mapDoctors,
  mapPatients,
  statusToBackend,
  type BackendAppointment,
  type BackendCustomer,
  type BackendDoctor,
} from "@/lib/mappers";
import { AppointmentDetailsDialog } from "@/components/admin/appointments/AppointmentDetailsDialog";
import { AppointmentFilters } from "@/components/admin/appointments/AppointmentFilters";
import { AppointmentFormDialog } from "@/components/admin/appointments/AppointmentFormDialog";
import { AppointmentStats } from "@/components/admin/appointments/AppointmentStats";
import {
  AppointmentTable,
  type AppointmentSortOrder,
} from "@/components/admin/appointments/AppointmentTable";
import { CancelConfirmationDialog } from "@/components/admin/appointments/CancelConfirmationDialog";
import { StatCardSkeleton, TableSkeleton } from "@/components/ui/Skeleton";
import { tactilePressProps } from "@/lib/gsap";
import { toast } from "sonner";
import type {
  Appointment,
  AppointmentFiltersState,
  AppointmentFormValues,
} from "@/types/appointment";
import type { Doctor } from "@/types/doctor";
import type { Patient } from "@/types/patient";

const pageSize = 8;

const defaultFilters: AppointmentFiltersState = {
  search: "",
  fromDate: "",
  toDate: "",
  doctor: "All",
  department: "All",
  status: "All",
};

type FormState =
  | { mode: "add" }
  | { mode: "edit"; appointment: Appointment }
  | null;

function toUtcIso(date: string, time: string): string {
  const [y, m, d] = date.split("-").map(Number);
  const [hh, mm] = time.split(":").map(Number);
  const local = new Date(y, (m || 1) - 1, d || 1, hh || 0, mm || 0, 0, 0);
  return local.toISOString();
}

export function AppointmentManagement() {
  const [appointments, setAppointments] = useState<Appointment[]>([]);
  const [doctors, setDoctors] = useState<Doctor[]>([]);
  const [patients, setPatients] = useState<Patient[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");
  const [filters, setFilters] = useState<AppointmentFiltersState>(defaultFilters);
  const [sortOrder, setSortOrder] = useState<AppointmentSortOrder>("desc");
  const [currentPage, setCurrentPage] = useState(1);
  const [formState, setFormState] = useState<FormState>(null);
  const [viewAppointment, setViewAppointment] =
    useState<Appointment | null>(null);
  const [appointmentToCancel, setAppointmentToCancel] =
    useState<Appointment | null>(null);
  const [announcement, setAnnouncement] = useState("");

  const doctorsById = useMemo(
    () => Object.fromEntries(doctors.map((doctor) => [doctor.id, doctor])),
    [doctors],
  );

  const doctorFilterOptions = useMemo(
    () =>
      [
        ...new Set([
          ...doctors.map((d) => d.name),
          ...appointments.map((a) => a.doctorName),
        ].filter(Boolean)),
      ].sort((a, b) => a.localeCompare(b)),
    [doctors, appointments],
  );

  const departmentFilterOptions = useMemo(
    () =>
      [
        ...new Set([
          ...doctors.map((d) => d.department),
          ...appointments.map((a) => a.department),
        ].filter(Boolean)),
      ].sort((a, b) => a.localeCompare(b)),
    [doctors, appointments],
  );

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      api.get<{ appointments: BackendAppointment[] }>("/api/appointments"),
      api.get<{ doctors: BackendDoctor[] }>("/api/doctors?include_unavailable=true"),
      api.get<{ customers: BackendCustomer[] }>("/api/customers"),
    ])
      .then(([apptRes, doctorRes, patientRes]) => {
        if (cancelled) return;
        const mappedDoctors = mapDoctors(doctorRes.doctors || []);
        const lookup = Object.fromEntries(mappedDoctors.map((d) => [d.id, d]));
        setDoctors(mappedDoctors);
        setAppointments(mapAppointments(apptRes.appointments || [], lookup));
        setPatients(mapPatients(patientRes.customers || []));
        setLoadError("");
        setLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        setLoadError(
          err instanceof Error ? err.message : "Could not load appointments.",
        );
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const filteredAppointments = useMemo(() => {
    const query = filters.search.trim().toLowerCase();

    return appointments
      .filter((appointment) => {
        const matchesSearch =
          !query ||
          [appointment.patientName, appointment.patientId, appointment.id].some(
            (value) => value.toLowerCase().includes(query),
          );
        const matchesDate =
          (!filters.fromDate || appointment.date >= filters.fromDate) &&
          (!filters.toDate || appointment.date <= filters.toDate);
        const matchesDoctor =
          filters.doctor === "All" ||
          appointment.doctorName === filters.doctor;
        const matchesDepartment =
          filters.department === "All" ||
          appointment.department === filters.department;
        const matchesStatus =
          filters.status === "All" ||
          appointment.status === filters.status;

        return (
          matchesSearch &&
          matchesDate &&
          matchesDoctor &&
          matchesDepartment &&
          matchesStatus
        );
      })
      .sort((first, second) => {
        const dateComparison =
          first.date.localeCompare(second.date) ||
          first.time.localeCompare(second.time);

        return sortOrder === "asc" ? dateComparison : -dateComparison;
      });
  }, [appointments, filters, sortOrder]);

  const pageCount = Math.max(1, Math.ceil(filteredAppointments.length / pageSize));
  const pageAppointments = filteredAppointments.slice(
    (currentPage - 1) * pageSize,
    currentPage * pageSize,
  );

  const updateFilters = (nextFilters: AppointmentFiltersState) => {
    setFilters(nextFilters);
    setCurrentPage(1);
  };

  const resetFilters = () => {
    setFilters(defaultFilters);
    setCurrentPage(1);
    toast.info("Filters cleared", { id: "apt-filters-reset" });
  };

  const saveAppointment = async (values: AppointmentFormValues) => {
    if (!formState) return;
    setSaving(true);
    setFormError("");

    try {
      if (formState.mode === "edit") {
        const existing = formState.appointment;
        const newIso = toUtcIso(values.date, values.time);
        const updated = await api.patch<BackendAppointment>(
          `/api/appointments/${existing.id}`,
          {
            doctor_id: values.doctorId || existing.doctorId,
            service: values.appointmentType,
            department: values.department,
            reason: values.reason,
            appointment_start: newIso,
            status: statusToBackend(values.status),
          },
        );
        const mapped = mapAppointment(updated, doctorsById);

        setAppointments((current) =>
          current.map((appointment) =>
            appointment.id === existing.id ? mapped : appointment,
          ),
        );
        setAnnouncement(`${mapped.patientName || values.patientName}'s appointment was updated.`);
        toast.success(
          `Appointment marked as ${mapped.status}`,
          { id: `admin-apt-update-${existing.id}` },
        );
      } else {
        if (!values.doctorId) {
          setFormError("Select a doctor.");
          return;
        }
        if (!values.patientId) {
          setFormError("Select a patient.");
          return;
        }
        const payload = {
          user_id: values.patientId,
          doctor_id: values.doctorId,
          service: values.appointmentType,
          appointment_start: toUtcIso(values.date, values.time),
          reason: values.reason,
          department: values.department,
        };
        const created = await api.post<BackendAppointment>(
          "/api/appointments",
          payload,
        );
        const mapped = mapAppointment(created, doctorsById);
        setAppointments((current) => [mapped, ...current]);
        setAnnouncement("Appointment booked successfully.");
        toast.success(
          `New appointment scheduled for ${mapped.patientName || "patient"}`,
          { id: "admin-apt-create" },
        );
      }

      setFormState(null);
      setCurrentPage(1);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not save the appointment.";
      setFormError(msg);
      toast.error(msg, { id: "admin-apt-error" });
    } finally {
      setSaving(false);
    }
  };

  const confirmCancellation = async () => {
    if (!appointmentToCancel) return;
    setSaving(true);
    setFormError("");
    try {
      await api.patch(`/api/appointments/${appointmentToCancel.id}/cancel`);
      toast.success("Appointment cancelled", {
        id: `admin-apt-cancel-${appointmentToCancel.id}`,
      });
      setAppointments((current) =>
        current.map((appointment) =>
          appointment.id === appointmentToCancel.id
            ? { ...appointment, status: "Cancelled" }
            : appointment,
        ),
      );
      setAnnouncement("Appointment cancelled.");
      setAppointmentToCancel(null);
    } catch (err) {
      setLoadError(
        err instanceof Error ? err.message : "Could not cancel appointment.",
      );
      setAppointmentToCancel(null);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      <header className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <nav aria-label="Breadcrumb" className="mb-2 flex items-center gap-1.5">
            <Link
              className="inline-flex items-center gap-1 text-xs text-muted transition-colors hover:text-secondary"
              href="/admin/dashboard"
            >
              <House aria-hidden="true" size={13} />
              Dashboard
            </Link>
            <ChevronRight aria-hidden="true" className="text-muted" size={13} />
            <span aria-current="page" className="text-xs font-medium text-text">
              Appointments
            </span>
          </nav>
          <h1 className="text-2xl font-semibold text-primary">
            Appointment management
          </h1>
          <p className="mt-1 text-sm text-muted">
            Manage and monitor hospital appointments.
          </p>
        </div>

        <button
          className="inline-flex h-10 items-center justify-center gap-2 self-start rounded-md bg-[#2A7B67] px-4 text-sm font-medium text-white transition-colors hover:bg-[#216353] sm:self-auto"
          onClick={() => {
            setFormError("");
            setFormState({ mode: "add" });
          }}
          type="button"
          {...tactilePressProps}
        >
          <CalendarPlus aria-hidden="true" size={17} />
          Add Appointment
        </button>
      </header>

      {announcement && (
        <p
          aria-live="polite"
          className="rounded-md border border-[#2A7B67]/20 bg-[#E6F2EE] px-4 py-3 text-sm font-medium text-[#2A7B67]"
          role="status"
        >
          {announcement}
        </p>
      )}

      {loadError && (
        <p
          className="rounded-md border border-[#C2594A]/20 bg-[#FBECE9] px-4 py-3 text-sm text-[#C2594A]"
          role="alert"
        >
          {loadError}
        </p>
      )}

      {loading ? (
        <div className="space-y-6">
          <StatCardSkeleton count={4} />
          <TableSkeleton rows={6} showAvatar={true} />
        </div>
      ) : (
        <>
          <AppointmentStats appointments={appointments} />

          <AppointmentFilters
            departments={departmentFilterOptions}
            doctors={doctorFilterOptions}
            filters={filters}
            onChange={updateFilters}
            onReset={resetFilters}
          />

          <AppointmentTable
            appointments={pageAppointments}
            currentPage={currentPage}
            pageCount={pageCount}
            pageSize={pageSize}
            sortOrder={sortOrder}
            totalAppointments={filteredAppointments.length}
            onCancel={setAppointmentToCancel}
            onEdit={(appointment) => {
              setFormError("");
              setFormState({ mode: "edit", appointment });
            }}
            onPageChange={setCurrentPage}
            onSort={() =>
              setSortOrder((current) => (current === "asc" ? "desc" : "asc"))
            }
            onView={setViewAppointment}
          />
        </>
      )}

      {viewAppointment && (
        <AppointmentDetailsDialog
          appointment={viewAppointment}
          onClose={() => setViewAppointment(null)}
        />
      )}

      {formState && (
        <AppointmentFormDialog
          appointment={
            formState.mode === "edit" ? formState.appointment : undefined
          }
          doctors={doctors}
          error={formError}
          patients={patients}
          saving={saving}
          onClose={() => setFormState(null)}
          onSave={saveAppointment}
        />
      )}

      {appointmentToCancel && (
        <CancelConfirmationDialog
          appointment={appointmentToCancel}
          onClose={() => setAppointmentToCancel(null)}
          onConfirm={confirmCancellation}
        />
      )}
    </div>
  );
}

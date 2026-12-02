"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  Activity,
  ChevronRight,
  CircleUserRound,
  House,
  UserPlus,
  UsersRound,
  UserX,
} from "lucide-react";
import { api } from "@/lib/api";
import { mapPatient, mapPatients, type BackendCustomer } from "@/lib/mappers";
import { patientBloodGroups } from "@/data/patients";
import { PatientFormDialog } from "@/components/admin/patients/PatientFormDialog";
import {
  PatientProfileDialog,
  RemovePatientDialog,
} from "@/components/admin/patients/PatientDialogs";
import { PatientTable, type PatientSortKey } from "@/components/admin/patients/PatientTable";
import { StatCardSkeleton, TableSkeleton } from "@/components/ui/Skeleton";
import { AnimatedCounter } from "@/components/ui/AnimatedCounter";
import { tactilePressProps } from "@/lib/gsap";
import { toast } from "sonner";
import type {
  Patient,
  PatientFiltersState,
  PatientFormValues,
} from "@/types/patient";

const pageSize = 8;
const defaultFilters: PatientFiltersState = {
  search: "",
  gender: "All",
  ageGroup: "All",
  bloodGroup: "All",
  status: "All",
  registrationFrom: "",
  registrationTo: "",
};

type FormState = { mode: "add" } | { mode: "edit"; patient: Patient } | null;
type SortOrder = "asc" | "desc";

function getAge(dateOfBirth: string) {
  if (!dateOfBirth) return 30;
  const [year, month, day] = dateOfBirth.split("-").map(Number);
  if (!year) return 30;
  const now = new Date();
  let age = now.getFullYear() - year;
  const m = now.getMonth() + 1;
  if (m < (month || 1) || (m === (month || 1) && now.getDate() < (day || 1))) {
    age -= 1;
  }
  return Math.max(0, age);
}

function ageGroup(age: number) {
  return age < 18 ? "Child" : age >= 65 ? "Senior" : "Adult";
}

export function PatientManagement() {
  const [patients, setPatients] = useState<Patient[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");
  const [filters, setFilters] = useState<PatientFiltersState>(defaultFilters);
  const [sortKey, setSortKey] = useState<PatientSortKey>("name");
  const [sortOrder, setSortOrder] = useState<SortOrder>("asc");
  const [currentPage, setCurrentPage] = useState(1);
  const [formState, setFormState] = useState<FormState>(null);
  const [viewPatient, setViewPatient] = useState<Patient | null>(null);
  const [patientToRemove, setPatientToRemove] = useState<Patient | null>(null);
  const [announcement, setAnnouncement] = useState("");

  useEffect(() => {
    let cancelled = false;
    api
      .get<{ customers: BackendCustomer[] }>("/api/customers")
      .then((res) => {
        if (cancelled) return;
        setPatients(mapPatients(res.customers || []));
        setLoadError("");
        setLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        setLoadError(
          err instanceof Error ? err.message : "Could not load patients.",
        );
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const total = patients.length;
  const activeCount = patients.filter((p) => p.status === "Active").length;
  const inactiveCount = patients.filter((p) => p.status === "Inactive").length;
  const newThisMonth = patients.filter((p) => {
    const d = new Date(p.registrationDate);
    const now = new Date();
    return (
      !Number.isNaN(d.getTime()) &&
      d.getMonth() === now.getMonth() &&
      d.getFullYear() === now.getFullYear()
    );
  }).length;

  const patientStats = [
    { label: "Total Patients", value: String(total), note: "Registered patients", icon: UsersRound, tone: "text-[#2A7B67] bg-[#E6F2EE]" },
    { label: "Active Patients", value: String(activeCount), note: "Currently receiving care", icon: Activity, tone: "text-[#2A7B67] bg-[#E6F2EE]" },
    { label: "New Patients This Month", value: String(newThisMonth), note: "New registrations", icon: UserPlus, tone: "text-[#2A7B67] bg-[#E6F2EE]" },
    { label: "Inactive Patients", value: String(inactiveCount), note: "Not currently active", icon: UserX, tone: "text-[#D97736] bg-[#FDF1E8]" },
  ];

  const filteredPatients = useMemo(() => {
    const query = filters.search.trim().toLowerCase();
    return patients
      .filter((patient) => {
        const matchesSearch =
          !query ||
          [patient.name, patient.id, patient.phone].some((value) =>
            value.toLowerCase().includes(query),
          );
        const matchesGender =
          filters.gender === "All" || patient.gender === filters.gender;
        const matchesAge =
          filters.ageGroup === "All" ||
          ageGroup(getAge(patient.dateOfBirth)) === filters.ageGroup;
        const matchesBlood =
          filters.bloodGroup === "All" ||
          patient.bloodGroup === filters.bloodGroup;
        const matchesStatus =
          filters.status === "All" || patient.status === filters.status;
        const matchesRegistration =
          (!filters.registrationFrom ||
            patient.registrationDate >= filters.registrationFrom) &&
          (!filters.registrationTo ||
            patient.registrationDate <= filters.registrationTo);
        return (
          matchesSearch &&
          matchesGender &&
          matchesAge &&
          matchesBlood &&
          matchesStatus &&
          matchesRegistration
        );
      })
      .sort((first, second) => {
        let comparison = 0;
        if (sortKey === "age") {
          comparison = getAge(first.dateOfBirth) - getAge(second.dateOfBirth);
        } else if (sortKey === "registrationDate") {
          comparison = first.registrationDate.localeCompare(second.registrationDate);
        } else {
          comparison = first[sortKey].localeCompare(second[sortKey]);
        }
        return sortOrder === "asc" ? comparison : -comparison;
      });
  }, [filters, patients, sortKey, sortOrder]);

  const pageCount = Math.max(1, Math.ceil(filteredPatients.length / pageSize));
  const visiblePage = Math.min(currentPage, pageCount);
  const pagePatients = filteredPatients.slice(
    (visiblePage - 1) * pageSize,
    visiblePage * pageSize,
  );

  const updateFilters = (updates: Partial<PatientFiltersState>) => {
    setFilters((current) => ({ ...current, ...updates }));
    setCurrentPage(1);
  };

  const changeSort = (key: PatientSortKey) => {
    if (key === sortKey) {
      setSortOrder((current) => (current === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortOrder("asc");
    }
  };

  const savePatient = async (values: PatientFormValues) => {
    if (!formState) return;
    setSaving(true);
    setFormError("");
    const payload = {
      name: values.name,
      email: values.email,
      gender: values.gender,
      date_of_birth: values.dateOfBirth,
      blood_group: values.bloodGroup,
      phone: values.phone,
      address: values.address,
      city: values.city,
      registration_date: values.registrationDate,
      status: values.status,
      medical_conditions: values.medicalConditions,
      allergies: values.allergies,
      medications: values.medications,
      emergency_contact: values.emergencyContact,
    };

    try {
      if (formState.mode === "edit") {
        const { patient } = formState;
        const res = await api.put<{ customer: BackendCustomer }>(
          `/api/customers/${patient.id}`,
          payload,
        );
        const mapped = mapPatient(res.customer);
        setPatients((current) =>
          current.map((item) => (item.id === patient.id ? mapped : item)),
        );
        setAnnouncement(`${mapped.name}’s patient record was updated.`);
        toast.success(`${mapped.name}'s patient record was updated`, {
          id: `patient-update-${mapped.id}`,
        });
      } else {
        const res = await api.post<{ customer: BackendCustomer }>(
          "/api/customers",
          payload,
        );
        const mapped = mapPatient(res.customer);
        setPatients((current) => [mapped, ...current]);
        setAnnouncement(`${mapped.name} was added to the patient directory.`);
        toast.success("New patient registered", { id: "patient-create" });
      }
      setFormState(null);
      setCurrentPage(1);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not save patient record.";
      setFormError(msg);
      toast.error(msg, { id: "patient-save-error" });
    } finally {
      setSaving(false);
    }
  };

  const confirmRemove = async () => {
    if (!patientToRemove) return;
    const target = patientToRemove;
    setLoadError("");
    try {
      await api.delete(`/api/customers/${target.id}`);
      setPatients((current) =>
        current.filter((patient) => patient.id !== target.id),
      );
      setAnnouncement(`${target.name}’s patient record was removed.`);
      toast.success("Patient record removed", { id: `patient-remove-${target.id}` });
      setPatientToRemove(null);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not delete patient record.";
      setLoadError(msg);
      toast.error(msg, { id: "patient-remove-error" });
      setPatientToRemove(null);
    }
  };

  const updateStatus = async (patient: Patient, status: Patient["status"]) => {
    const previous = patient.status;
    setLoadError("");
    setPatients((current) =>
      current.map((item) =>
        item.id === patient.id ? { ...item, status } : item,
      ),
    );
    try {
      await api.patch(`/api/customers/${patient.id}/status`, { status });
      setAnnouncement(`${patient.name}’s status changed to ${status}.`);
      toast.success("Patient status updated", { id: `patient-status-${patient.id}` });
    } catch (err) {
      setPatients((current) =>
        current.map((item) =>
          item.id === patient.id ? { ...item, status: previous } : item,
        ),
      );
      const msg = err instanceof Error ? err.message : "Could not update patient status.";
      setLoadError(msg);
      toast.error(msg, { id: `patient-status-error-${patient.id}` });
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
              Patients
            </span>
          </nav>
          <h1 className="text-2xl font-semibold text-primary">
            Patient management
          </h1>
          <p className="mt-1 text-sm text-muted">
            Manage patient records and appointment information.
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
          <UserPlus aria-hidden="true" size={17} />
          Add patient
        </button>
      </header>

      {loadError && (
        <p
          className="rounded-md border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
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
          <section aria-label="Patient statistics" className="grid gap-4 sm:grid-cols-2 2xl:grid-cols-4">
        {patientStats.map((stat) => {
          const Icon = stat.icon;
          return (
            <article
              data-motion="card"
              className="flex items-center gap-4 rounded-lg border border-border bg-card p-4 md:p-5"
              key={stat.label}
            >
              <span className={`flex size-10 shrink-0 items-center justify-center rounded-md ${stat.tone}`}>
                <Icon aria-hidden="true" size={20} strokeWidth={1.5} />
              </span>
              <div className="min-w-0">
                <p className="text-sm text-muted">{stat.label}</p>
                <p className="mt-0.5 font-heading text-2xl font-semibold tabular-nums text-primary">
                  <AnimatedCounter value={stat.value} />
                </p>
                <p className="mt-0.5 text-xs text-muted">{stat.note}</p>
              </div>
            </article>
          );
        })}
      </section>

      <section
        aria-label="Filter patients"
        className="rounded-lg border border-border bg-card p-4 md:p-5"
      >
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-[minmax(210px,2fr)_1fr_1fr_1fr_1fr_1fr_1fr_auto]">
          <label>
            <span className="mb-1.5 block text-xs font-medium text-muted">Search</span>
            <span className="flex h-10 items-center gap-2 rounded-md border border-border px-3 focus-within:border-secondary focus-within:ring-2 focus-within:ring-secondary/15">
              <CircleUserRound aria-hidden="true" className="text-muted" size={16} />
              <input
                aria-label="Search patients by name, patient ID or phone"
                className="min-w-0 flex-1 bg-transparent text-sm text-text outline-none placeholder:text-muted"
                onChange={(event) => updateFilters({ search: event.target.value })}
                placeholder="Name, ID or phone"
                type="search"
                value={filters.search}
              />
            </span>
          </label>
          <FilterSelect
            label="Gender"
            value={filters.gender}
            options={["Female", "Male", "Non-binary"]}
            onChange={(value) => updateFilters({ gender: value as PatientFiltersState["gender"] })}
          />
          <FilterSelect
            label="Age group"
            value={filters.ageGroup}
            options={["Child", "Adult", "Senior"]}
            onChange={(value) => updateFilters({ ageGroup: value as PatientFiltersState["ageGroup"] })}
          />
          <FilterSelect
            label="Blood group"
            value={filters.bloodGroup}
            options={patientBloodGroups}
            onChange={(value) => updateFilters({ bloodGroup: value as PatientFiltersState["bloodGroup"] })}
          />
          <FilterSelect
            label="Status"
            value={filters.status}
            options={["Active", "Inactive"]}
            onChange={(value) => updateFilters({ status: value as PatientFiltersState["status"] })}
          />
          <DateFilter
            label="Registered from"
            value={filters.registrationFrom}
            onChange={(registrationFrom) => updateFilters({ registrationFrom })}
          />
          <DateFilter
            label="Registered to"
            value={filters.registrationTo}
            onChange={(registrationTo) => updateFilters({ registrationTo })}
          />
          <button
            className="h-10 self-end rounded-md border border-border px-3 text-sm font-medium text-muted transition-colors hover:border-secondary hover:text-secondary"
            onClick={() => {
              setFilters(defaultFilters);
              setCurrentPage(1);
            }}
            type="button"
          >
            Reset
          </button>
        </div>
      </section>

      {announcement && (
        <p
          aria-atomic="true"
          aria-live="polite"
          className="fixed bottom-5 right-5 z-40 max-w-[calc(100vw-2.5rem)] rounded-md border border-[#2A7B67]/20 bg-white px-4 py-3 text-sm font-medium text-[#2A7B67] shadow-lg"
          role="status"
        >
          {announcement}
        </p>
      )}
      <section aria-label="Patient directory">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-muted" aria-live="polite">
            Showing <span className="font-semibold text-text">{filteredPatients.length}</span> of {patients.length} patients
          </p>
          <label className="flex items-center gap-2 text-xs font-medium text-muted">
            Sort by
            <select
              aria-label="Sort patients by"
              className="h-9 rounded-md border border-border bg-card px-2.5 text-sm text-text outline-none focus:border-secondary"
              onChange={(event) => {
                setSortKey(event.target.value as PatientSortKey);
                setSortOrder("asc");
              }}
              value={sortKey}
            >
              <option value="name">Name</option>
              <option value="id">Patient ID</option>
              <option value="age">Age</option>
              <option value="registrationDate">Registration date</option>
            </select>
          </label>
        </div>
        <PatientTable
          patients={pagePatients}
          currentPage={visiblePage}
          pageCount={pageCount}
          pageSize={pageSize}
          sortKey={sortKey}
          sortOrder={sortOrder}
          totalPatients={filteredPatients.length}
          onPageChange={setCurrentPage}
          onSort={changeSort}
          onStatusChange={updateStatus}
          onView={setViewPatient}
          onEdit={(patient) => {
            setFormError("");
            setFormState({ mode: "edit", patient });
          }}
          onRemove={setPatientToRemove}
          onReset={() => {
            setFilters(defaultFilters);
            setCurrentPage(1);
          }}
        />
      </section>

      {formState && (
        <PatientFormDialog
          error={formError}
          patient={formState.mode === "edit" ? formState.patient : undefined}
          saving={saving}
          onClose={() => setFormState(null)}
          onSave={savePatient}
        />
      )}
      {viewPatient && (
        <PatientProfileDialog
          patient={patients.find((patient) => patient.id === viewPatient.id) ?? viewPatient}
          onClose={() => setViewPatient(null)}
          onEdit={() => {
            const patient = patients.find((item) => item.id === viewPatient.id);
            setViewPatient(null);
            if (patient) setFormState({ mode: "edit", patient });
          }}
        />
      )}
      {patientToRemove && (
        <RemovePatientDialog
          patient={patientToRemove}
          onClose={() => setPatientToRemove(null)}
          onConfirm={confirmRemove}
        />
      )}
        </>
      )}
    </div>
  );
}

function FilterSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: string[];
  onChange: (value: string) => void;
}) {
  return (
    <label>
      <span className="mb-1.5 block text-xs font-medium text-muted">{label}</span>
      <select
        aria-label={`Filter by ${label.toLowerCase()}`}
        className="h-10 w-full rounded-md border border-border bg-card px-2.5 text-sm text-text outline-none focus:border-secondary"
        onChange={(event) => onChange(event.target.value)}
        value={value}
      >
        <option value="All">All {label.toLowerCase()}</option>
        {options.map((option) => <option key={option}>{option}</option>)}
      </select>
    </label>
  );
}

function DateFilter({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label>
      <span className="mb-1.5 block text-xs font-medium text-muted">{label}</span>
      <input
        aria-label={label}
        className="h-10 w-full min-w-0 rounded-md border border-border bg-card px-2 text-sm text-text outline-none focus:border-secondary"
        onChange={(event) => onChange(event.target.value)}
        type="date"
        value={value}
      />
    </label>
  );
}

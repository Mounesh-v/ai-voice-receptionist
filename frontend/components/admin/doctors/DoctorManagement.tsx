"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  BadgeCheck,
  CalendarOff,
  ChevronRight,
  CircleX,
  Grid2X2,
  House,
  List,
  Plus,
  RotateCcw,
  Search,
  UsersRound,
} from "lucide-react";
import type { ReactNode } from "react";
import { api } from "@/lib/api";
import { mapDoctor, mapDoctors, type BackendDoctor } from "@/lib/mappers";
import { doctorDepartments } from "@/data/doctors";
import { DoctorFormDialog } from "@/components/admin/doctors/DoctorFormDialog";
import { StatCardSkeleton, TableSkeleton } from "@/components/ui/Skeleton";
import { AnimatedCounter } from "@/components/ui/AnimatedCounter";
import { tactilePressProps } from "@/lib/gsap";
import { toast } from "sonner";
import {
  DoctorProfileDialog,
  DoctorScheduleDialog,
  RemoveDoctorDialog,
} from "@/components/admin/doctors/DoctorDialogs";
import { DoctorList } from "@/components/admin/doctors/DoctorList";
import type {
  Doctor,
  DoctorAvailability,
  DoctorFiltersState,
  DoctorFormValues,
  DoctorSchedule,
} from "@/types/doctor";

type FormState =
  | { mode: "add"; initialId: string }
  | { mode: "edit"; doctor: Doctor }
  | null;
type ViewState = "grid" | "table";

const defaultFilters: DoctorFiltersState = {
  search: "",
  department: "All",
  specialization: "All",
  availability: "All",
};

export function DoctorManagement() {
  const [doctors, setDoctors] = useState<Doctor[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [saving, setSaving] = useState(false);
  const [filters, setFilters] = useState<DoctorFiltersState>(defaultFilters);
  const [view, setView] = useState<ViewState>("grid");
  const [formState, setFormState] = useState<FormState>(null);
  const [viewDoctor, setViewDoctor] = useState<Doctor | null>(null);
  const [scheduleDoctor, setScheduleDoctor] = useState<Doctor | null>(null);
  const [removeDoctor, setRemoveDoctor] = useState<Doctor | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const objectUrls = useRef(new Set<string>());
  const nextIdNumber = useRef(1);

  useEffect(
    () => () => {
      objectUrls.current.forEach((url) => URL.revokeObjectURL(url));
      objectUrls.current.clear();
    },
    [],
  );

  useEffect(() => {
    let cancelled = false;
    api
      .get<{ doctors: BackendDoctor[] }>("/api/doctors?include_unavailable=true")
      .catch(async () =>
        api.get<{ doctors: BackendDoctor[] }>("/api/doctors"),
      )
      .then((res) => {
        if (cancelled) return;
        setDoctors(mapDoctors(res.doctors || []));
        setLoadError("");
        setLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        setLoadError(
          err instanceof Error ? err.message : "Could not load doctors.",
        );
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const filteredDoctors = useMemo(() => {
    const query = filters.search.trim().toLowerCase();
    return doctors.filter((doctor) => {
      const matchesSearch =
        !query ||
        doctor.name.toLowerCase().includes(query) ||
        doctor.id.toLowerCase().includes(query);
      const matchesDepartment =
        filters.department === "All" ||
        doctor.department === filters.department;
      const matchesSpecialization =
        filters.specialization === "All" ||
        doctor.specialization === filters.specialization;
      const matchesAvailability =
        filters.availability === "All" ||
        doctor.availability === filters.availability;
      return (
        matchesSearch &&
        matchesDepartment &&
        matchesSpecialization &&
        matchesAvailability
      );
    });
  }, [doctors, filters]);

  const specializations = useMemo(
    () =>
      [...new Set(doctors.map((doctor) => doctor.specialization))].sort(
        (first, second) => first.localeCompare(second),
      ),
    [doctors],
  );

  const departments = useMemo(
    () =>
      [
        ...new Set([
          ...doctorDepartments,
          ...doctors.map((doctor) => doctor.department).filter(Boolean),
        ]),
      ].sort((first, second) => first.localeCompare(second)),
    [doctors],
  );

  const availableCount = doctors.filter((d) => d.availability === "Available").length;
  const unavailableCount = doctors.filter((d) => d.availability === "Unavailable").length;
  const onLeaveCount = doctors.filter((d) => d.availability === "On Leave").length;

  const stats = [
    {
      label: "Total Doctors",
      value: String(doctors.length),
      note: "Across all departments",
      icon: UsersRound,
      tone: "text-[#2A7B67] bg-[#E6F2EE]",
    },
    {
      label: "Available Today",
      value: String(availableCount),
      note: "Ready for appointments",
      icon: BadgeCheck,
      tone: "text-[#2A7B67] bg-[#E6F2EE]",
    },
    {
      label: "Unavailable",
      value: String(unavailableCount),
      note: "Not available today",
      icon: CircleX,
      tone: "text-[#C2594A] bg-[#FBECE9]",
    },
    {
      label: "On Leave",
      value: String(onLeaveCount),
      note: "Currently away",
      icon: CalendarOff,
      tone: "text-[#D97736] bg-[#FDF1E8]",
    },
  ];

  const openAddForm = () => {
    let id = "";
    do {
      id = `DOC-${String(nextIdNumber.current).padStart(3, "0")}`;
      nextIdNumber.current += 1;
    } while (
      doctors.some((doctor) => doctor.id.toLowerCase() === id.toLowerCase())
    );
    setFormState({ mode: "add", initialId: id });
  };

  const saveDoctor = async (
    values: DoctorFormValues,
    photoFile?: File,
  ): Promise<string | undefined> => {
    const editedDoctor =
      formState?.mode === "edit" ? formState.doctor : undefined;
    const duplicateEmail = doctors.some(
      (doctor) =>
        doctor.email.toLowerCase() === values.email.toLowerCase() &&
        doctor.id !== editedDoctor?.id &&
        values.email,
    );
    if (duplicateEmail) return "That email address is already in use.";

    setSaving(true);
    try {
      let photoUrl = values.photoUrl ?? editedDoctor?.photoUrl;
      if (photoFile) {
        photoUrl = URL.createObjectURL(photoFile);
        objectUrls.current.add(photoUrl);
      }

      const payload = {
        name: values.name,
        email: values.email || undefined,
        phone: values.phone || undefined,
        department: values.department || undefined,
        specialization: values.specialization,
        qualification: values.qualification || undefined,
        experience: values.experienceYears,
        consultation_fee: values.consultationFee,
        availability: values.availability,
        available: values.availability === "Available",
        location: values.location || undefined,
        languages: values.languages,
        bio: values.bio || undefined,
        schedule: values.schedule,
      };

      if (editedDoctor) {
        const updated = await api.patch<{ doctor: BackendDoctor }>(
          `/api/doctors/${editedDoctor.id}`,
          payload,
        );
        const mapped = mapDoctor(updated.doctor);
        setDoctors((current) =>
          current.map((doctor) =>
            doctor.id === editedDoctor.id
              ? { ...mapped, photoUrl }
              : doctor,
          ),
        );
        setAnnouncement(`${mapped.name} was updated.`);
        toast.success(`Doctor ${mapped.name} updated`, { id: `doc-update-${mapped.id}` });
      } else {
        const created = await api.post<{ doctor: BackendDoctor }>(
          "/api/doctors",
          {
            id: values.id || undefined,
            ...payload,
          },
        );
        const mapped = mapDoctor(created.doctor);
        setDoctors((current) => [{ ...mapped, photoUrl }, ...current]);
        setAnnouncement(`${mapped.name} was added.`);
        toast.success(
          `Doctor ${mapped.name} added to ${mapped.department || "Hospital"}`,
          { id: "doc-create" },
        );
      }

      setFormState(null);
      return undefined;
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Could not save the doctor.";
      toast.error(msg, { id: "doc-save-error" });
      return msg;
    } finally {
      setSaving(false);
    }
  };

  const changeAvailability = async (
    doctor: Doctor,
    availability: DoctorAvailability,
  ) => {
    setLoadError("");
    const previous = doctor.availability;
    setDoctors((current) =>
      current.map((item) =>
        item.id === doctor.id ? { ...item, availability } : item,
      ),
    );
    try {
      const updated = await api.patch<{ doctor: BackendDoctor }>(
        `/api/doctors/${doctor.id}`,
        {
          availability,
          available: availability === "Available",
        },
      );
      const mapped = mapDoctor(updated.doctor);
      setDoctors((current) =>
        current.map((item) =>
          item.id === doctor.id ? { ...mapped, photoUrl: item.photoUrl } : item,
        ),
      );
      setAnnouncement(`${doctor.name}'s availability updated to ${availability}.`);
      toast.success("Doctor availability updated", { id: `doc-avail-${doctor.id}` });
    } catch (err) {
      setDoctors((current) =>
        current.map((item) =>
          item.id === doctor.id ? { ...item, availability: previous } : item,
        ),
      );
      const msg =
        err instanceof Error ? err.message : "Could not update doctor availability.";
      setLoadError(msg);
      toast.error(msg, { id: `doc-avail-err-${doctor.id}` });
    }
  };

  const saveSchedule = async (schedule: DoctorSchedule) => {
    if (!scheduleDoctor) return;
    setLoadError("");
    const normalized = Object.fromEntries(
      Object.entries(schedule).map(([day, shift]) => [day, { ...shift }]),
    ) as DoctorSchedule;
    try {
      const updated = await api.patch<{ doctor: BackendDoctor }>(
        `/api/doctors/${scheduleDoctor.id}`,
        { schedule: normalized },
      );
      const mapped = mapDoctor(updated.doctor);
      setDoctors((current) =>
        current.map((doctor) =>
          doctor.id === scheduleDoctor.id
            ? { ...mapped, photoUrl: doctor.photoUrl }
            : doctor,
        ),
      );
      setAnnouncement(`${scheduleDoctor.name}'s weekly schedule was updated.`);
      setScheduleDoctor(null);
    } catch (err) {
      setLoadError(
        err instanceof Error ? err.message : "Could not update doctor schedule.",
      );
    }
  };

  const confirmRemove = async () => {
    if (!removeDoctor) return;
    const target = removeDoctor;
    setLoadError("");
    try {
      await api.delete(`/api/doctors/${target.id}`);
      setDoctors((current) => current.filter((doctor) => doctor.id !== target.id));
      if (target.photoUrl) {
        URL.revokeObjectURL(target.photoUrl);
        objectUrls.current.delete(target.photoUrl);
      }
      setRemoveDoctor(null);
      setAnnouncement(`${target.name} was removed.`);
      toast.success("Doctor removed", { id: `doc-remove-${target.id}` });
    } catch (err) {
      setLoadError(
        err instanceof Error ? err.message : "Could not remove doctor.",
      );
      setRemoveDoctor(null);
    }
  };

  const editDoctor = (doctor: Doctor) => {
    setViewDoctor(null);
    setFormState({ mode: "edit", doctor });
  };

  const editSchedule = (doctor: Doctor) => {
    setViewDoctor(null);
    setScheduleDoctor(doctor);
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
              Doctors
            </span>
          </nav>
          <h1 className="text-2xl font-semibold text-primary">
            Doctor management
          </h1>
          <p className="mt-1 text-sm text-muted">
            Manage hospital doctors, departments and availability.
          </p>
        </div>
        <button
          className="inline-flex h-10 items-center justify-center gap-2 self-start rounded-md bg-[#2A7B67] px-4 text-sm font-medium text-white transition-colors hover:bg-[#216353] sm:self-auto"
          onClick={openAddForm}
          type="button"
          {...tactilePressProps}
        >
          <Plus aria-hidden="true" size={18} />
          Add doctor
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
          <section aria-label="Doctor statistics" className="grid gap-4 sm:grid-cols-2 2xl:grid-cols-4">
        {stats.map((stat) => {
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
        aria-label="Filter doctors"
        className="rounded-lg border border-border bg-card p-4 shadow-sm md:p-5"
      >
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-[minmax(220px,2fr)_1fr_1fr_1fr_auto]">
          <label>
            <span className="mb-1.5 block text-xs font-medium text-muted">
              Search
            </span>
            <span className="flex h-10 items-center gap-2 rounded-md border border-border px-3 text-muted focus-within:border-secondary focus-within:ring-2 focus-within:ring-secondary/15">
              <Search aria-hidden="true" size={16} />
              <input
                aria-label="Search doctors by name or doctor ID"
                className="min-w-0 flex-1 bg-transparent text-sm text-text outline-none placeholder:text-muted"
                onChange={(event) =>
                  setFilters((current) => ({
                    ...current,
                    search: event.target.value,
                  }))
                }
                placeholder="Name or doctor ID"
                type="search"
                value={filters.search}
              />
            </span>
          </label>
          <FilterSelect
            label="Department"
            onChange={(department) =>
              setFilters((current) => ({ ...current, department }))
            }
            options={departments}
            value={filters.department}
          />
          <FilterSelect
            label="Specialization"
            onChange={(specialization) =>
              setFilters((current) => ({ ...current, specialization }))
            }
            options={specializations}
            value={filters.specialization}
          />
          <label>
            <span className="mb-1.5 block text-xs font-medium text-muted">
              Availability
            </span>
            <select
              className="h-10 w-full rounded-md border border-border bg-card px-3 text-sm text-text outline-none focus:border-secondary"
              onChange={(event) =>
                setFilters((current) => ({
                  ...current,
                  availability: event.target.value as DoctorFiltersState["availability"],
                }))
              }
              value={filters.availability}
            >
              <option value="All">All availability</option>
              <option>Available</option>
              <option>On Leave</option>
              <option>Unavailable</option>
            </select>
          </label>
          <button
            className="inline-flex h-10 items-center justify-center gap-2 self-end rounded-md border border-border px-3 text-sm font-medium text-muted transition-colors hover:border-secondary hover:text-secondary"
            onClick={() => setFilters(defaultFilters)}
            type="button"
          >
            <RotateCcw aria-hidden="true" size={15} />
            Reset
          </button>
        </div>
      </section>

      <section aria-label="Doctor directory">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-muted" aria-live="polite">
            {loading ? (
              "Loading doctors..."
            ) : (
              <>
                Showing{" "}
                <span className="font-semibold text-text">
                  {filteredDoctors.length}
                </span>{" "}
                of {doctors.length} doctors
              </>
            )}
          </p>
          <div
            aria-label="Doctor directory view"
            className="inline-flex rounded-md border border-border bg-card p-1"
            role="group"
          >
            <ViewButton
              active={view === "grid"}
              label="Grid view"
              onClick={() => setView("grid")}
            >
              <Grid2X2 aria-hidden="true" size={16} />
            </ViewButton>
            <ViewButton
              active={view === "table"}
              label="Table view"
              onClick={() => setView("table")}
            >
              <List aria-hidden="true" size={16} />
            </ViewButton>
          </div>
        </div>
        <DoctorList
          doctors={filteredDoctors}
          onAvailabilityChange={changeAvailability}
          onEdit={editDoctor}
          onRemove={setRemoveDoctor}
          onSchedule={editSchedule}
          onView={setViewDoctor}
          view={view}
        />
      </section>

      {formState && (
        <DoctorFormDialog
          doctor={formState.mode === "edit" ? formState.doctor : undefined}
          initialId={formState.mode === "add" ? formState.initialId : undefined}
          saving={saving}
          onClose={() => setFormState(null)}
          onSave={saveDoctor}
        />
      )}
      {viewDoctor && (
        <DoctorProfileDialog
          doctor={viewDoctor}
          onClose={() => setViewDoctor(null)}
          onEdit={() => editDoctor(viewDoctor)}
          onSchedule={() => editSchedule(viewDoctor)}
        />
      )}
      {scheduleDoctor && (
        <DoctorScheduleDialog
          doctor={scheduleDoctor}
          onClose={() => setScheduleDoctor(null)}
          onSave={saveSchedule}
        />
      )}
      {removeDoctor && (
        <RemoveDoctorDialog
          doctor={removeDoctor}
          onClose={() => setRemoveDoctor(null)}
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
  onChange,
  options,
  value,
}: {
  label: string;
  onChange: (value: string) => void;
  options: string[];
  value: string;
}) {
  return (
    <label>
      <span className="mb-1.5 block text-xs font-medium text-muted">{label}</span>
      <select
        className="h-10 w-full rounded-md border border-border bg-card px-3 text-sm text-text outline-none focus:border-secondary"
        onChange={(event) => onChange(event.target.value)}
        value={value}
      >
        <option value="All">All {label.toLowerCase()}s</option>
        {options.map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    </label>
  );
}

function ViewButton({
  active,
  label,
  onClick,
  children,
}: {
  active: boolean;
  label: string;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      aria-label={label}
      aria-pressed={active}
      className={`flex size-8 items-center justify-center rounded transition-colors ${
        active
          ? "bg-secondary text-white"
          : "text-muted hover:bg-background hover:text-text"
      }`}
      onClick={onClick}
      type="button"
    >
      {children}
    </button>
  );
}

import type { Appointment, AppointmentStatus } from "@/types/appointment";
import type { Doctor, DoctorAvailability, DoctorSchedule } from "@/types/doctor";
import type { DocumentCategory, DocumentStatus, KnowledgeDocument } from "@/types/document";
import type { BloodGroup, Patient, PatientGender, PatientStatus } from "@/types/patient";

const DEFAULT_SCHEDULE: DoctorSchedule = {
  Monday: { enabled: true, start: "09:00", end: "17:00" },
  Tuesday: { enabled: true, start: "09:00", end: "17:00" },
  Wednesday: { enabled: true, start: "09:00", end: "17:00" },
  Thursday: { enabled: true, start: "09:00", end: "17:00" },
  Friday: { enabled: true, start: "09:00", end: "17:00" },
  Saturday: { enabled: false, start: "09:00", end: "13:00" },
  Sunday: { enabled: false, start: "09:00", end: "13:00" },
};

export type BackendAppointment = {
  appointment_id: string;
  user_id: string;
  customer_name?: string;
  customer_email?: string;
  doctor_id: string;
  doctor_name?: string | null;
  department?: string | null;
  service: string;
  reason?: string | null;
  appointment_start: string;
  appointment_end?: string;
  status: string;
  intake_summary?: {
    chief_complaint?: string;
    symptoms?: string[];
    department?: string;
    patient_notes?: string[];
    summary_line?: string;
    conversation_id?: string;
    generated_at?: string;
  } | null;
};

export type BackendDoctor = {
  doctor_id: string;
  name: string;
  email?: string | null;
  phone?: string | null;
  department?: string | null;
  specialization: string;
  qualification?: string | null;
  experience?: number | null;
  consultation_fee?: number | null;
  availability?: string;
  available?: boolean;
  location?: string | null;
  languages?: string[];
  bio?: string | null;
  photo_url?: string | null;
  schedule?: Partial<DoctorSchedule>;
};

export type BackendCustomer = {
  user_id: string;
  name: string;
  email: string;
  phone?: string | null;
  address?: string | null;
  city?: string | null;
  gender?: string | null;
  date_of_birth?: string | null;
  blood_group?: string | null;
  status?: string | null;
  medical_conditions?: string[] | null;
  allergies?: string[] | null;
  medications?: string[] | null;
  registration_date?: string | null;
  created_at?: string | null;
  emergency_contact?:
    | string
    | { name?: string; relationship?: string; phone?: string }
    | null;
};

export type BackendKnowledgeDocument = {
  doc_id: string;
  filename: string;
  business_id?: string;
  category?: string;
  description?: string;
  size_bytes?: number;
  page_count?: number;
  chunk_count?: number;
  stored_count?: number;
  status?: string;
  uploaded_by?: string;
  upload_date?: string;
  last_updated?: string;
};

export function mapStatus(status: string): AppointmentStatus {
  switch (status) {
    case "cancelled":
      return "Cancelled";
    case "pending":
      return "Pending";
    case "completed":
      return "Completed";
    case "scheduled":
    default:
      return "Confirmed";
  }
}

export function statusToBackend(status: AppointmentStatus): string {
  switch (status) {
    case "Cancelled":
      return "cancelled";
    case "Pending":
      return "pending";
    case "Completed":
      return "completed";
    case "Confirmed":
    default:
      return "scheduled";
  }
}

export function mapAppointment(
  doc: BackendAppointment,
  doctorsById?: Record<string, Doctor>,
): Appointment {
  const start = new Date(doc.appointment_start);
  const valid = !Number.isNaN(start.getTime());
  const date = valid
    ? `${start.getFullYear()}-${String(start.getMonth() + 1).padStart(2, "0")}-${String(start.getDate()).padStart(2, "0")}`
    : "";
  const time = valid
    ? `${String(start.getHours()).padStart(2, "0")}:${String(start.getMinutes()).padStart(2, "0")}`
    : "";

  const matchedDoctor = doctorsById?.[doc.doctor_id];

  return {
    id: doc.appointment_id,
    patientName: doc.customer_name || "",
    patientId: doc.user_id || "",
    doctorName: doc.doctor_name || matchedDoctor?.name || doc.doctor_id,
    department:
      doc.department ||
      matchedDoctor?.department ||
      matchedDoctor?.specialization ||
      "General",
    date,
    time,
    appointmentType: (doc.service as Appointment["appointmentType"]) || "Consultation",
    status: mapStatus(doc.status),
    reason: doc.reason || "",
    doctorId: doc.doctor_id,
    intakeSummary: doc.intake_summary
      ? {
          chiefComplaint: doc.intake_summary.chief_complaint || "",
          symptoms: doc.intake_summary.symptoms || [],
          department: doc.intake_summary.department || "",
          patientNotes: doc.intake_summary.patient_notes || [],
          summaryLine: doc.intake_summary.summary_line || "",
          conversationId: doc.intake_summary.conversation_id,
          generatedAt: doc.intake_summary.generated_at,
        }
      : null,
  };
}

export function mapDoctor(doc: BackendDoctor): Doctor {
  const availability: DoctorAvailability =
    doc.availability === "On Leave"
      ? "On Leave"
      : doc.availability === "Unavailable" || doc.available === false
        ? "Unavailable"
        : "Available";

  return {
    id: doc.doctor_id,
    name: doc.name,
    email: doc.email || "",
    phone: doc.phone || "",
    department: doc.department || doc.specialization || "General",
    specialization: doc.specialization,
    qualification: doc.qualification || "",
    experienceYears: doc.experience ?? 0,
    consultationFee: doc.consultation_fee ?? 0,
    availability,
    location: doc.location || "",
    languages: doc.languages?.length ? doc.languages : ["English"],
    bio: doc.bio || "",
    photoUrl: doc.photo_url || undefined,
    schedule: { ...DEFAULT_SCHEDULE, ...(doc.schedule || {}) } as DoctorSchedule,
  };
}

function calculateAge(dateOfBirth?: string | null): number {
  if (!dateOfBirth) return 30;
  const [year, month, day] = dateOfBirth.split("-").map(Number);
  if (!year) return 30;
  const today = new Date();
  let age = today.getFullYear() - year;
  const monthDiff = today.getMonth() + 1 - (month || 1);
  if (monthDiff < 0 || (monthDiff === 0 && today.getDate() < (day || 1))) {
    age -= 1;
  }
  return Math.max(0, age);
}

export function calculatePatientAge(dateOfBirth?: string | null): number {
  return calculateAge(dateOfBirth);
}

export function mapPatient(doc: BackendCustomer): Patient {
  const registrationDate = doc.registration_date
    ? String(doc.registration_date).slice(0, 10)
    : doc.created_at
      ? String(doc.created_at).slice(0, 10)
      : new Date().toISOString().slice(0, 10);

  const gender: PatientGender =
    doc.gender === "Male" || doc.gender === "Non-binary" ? doc.gender : "Female";
  const status: PatientStatus = doc.status === "Inactive" ? "Inactive" : "Active";
  const validBloodGroups: BloodGroup[] = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"];
  const bloodGroup: BloodGroup = validBloodGroups.includes(doc.blood_group as BloodGroup)
    ? (doc.blood_group as BloodGroup)
    : "O+";

  const emergencyContact =
    doc.emergency_contact && typeof doc.emergency_contact === "object"
      ? {
          name: doc.emergency_contact.name || "",
          relationship: doc.emergency_contact.relationship || "",
          phone: doc.emergency_contact.phone || "",
        }
      : {
          name: "",
          relationship: "",
          phone: typeof doc.emergency_contact === "string" ? doc.emergency_contact : "",
        };

  return {
    id: doc.user_id,
    name: doc.name,
    gender,
    dateOfBirth: doc.date_of_birth || "1990-01-01",
    bloodGroup,
    email: doc.email,
    phone: doc.phone || "",
    address: doc.address || "",
    city: doc.city || "",
    registrationDate,
    status,
    medicalConditions: Array.isArray(doc.medical_conditions) ? doc.medical_conditions : [],
    allergies: Array.isArray(doc.allergies) ? doc.allergies : [],
    medications: Array.isArray(doc.medications) ? doc.medications : [],
    emergencyContact,
  };
}

export function mapDocument(doc: BackendKnowledgeDocument): KnowledgeDocument {
  const validCategories: DocumentCategory[] = [
    "Hospital Information",
    "Doctor Information",
    "Departments",
    "Appointment Policies",
    "Medical Services",
    "FAQs",
    "Emergency Information",
    "General Documents",
  ];
  const validStatuses: DocumentStatus[] = ["Active", "Processing", "Failed", "Draft"];
  const today = new Date().toISOString().slice(0, 10);

  return {
    id: doc.doc_id,
    name: doc.filename,
    fileType: "PDF",
    sizeBytes: doc.size_bytes ?? 0,
    category: validCategories.includes(doc.category as DocumentCategory)
      ? (doc.category as DocumentCategory)
      : "General Documents",
    uploadDate: doc.upload_date || today,
    lastUpdated: doc.last_updated || doc.upload_date || today,
    status: validStatuses.includes(doc.status as DocumentStatus)
      ? (doc.status as DocumentStatus)
      : "Active",
    uploadedBy: doc.uploaded_by || "Admin",
    description: doc.description || "",
    objectUrl: null,
  };
}

export function mapDoctors(doctors: BackendDoctor[]): Doctor[] {
  return doctors.map(mapDoctor);
}

export function mapAppointments(
  appointments: BackendAppointment[],
  doctorsById?: Record<string, Doctor>,
): Appointment[] {
  return appointments.map((doc) => mapAppointment(doc, doctorsById));
}

export function mapPatients(customers: BackendCustomer[]): Patient[] {
  return customers.map(mapPatient);
}

export function mapDocuments(documents: BackendKnowledgeDocument[]): KnowledgeDocument[] {
  return documents.map(mapDocument);
}

export function getInitials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .slice(0, 2)
    .join("");
}

"use client";

import {
  MapPin,
  Phone,
  Mail,
  Clock,
  Building2,
  Stethoscope,
  HeartPulse,
  UserCheck,
  ShieldAlert,
  Calendar,
} from "lucide-react";

export default function HospitalInfoView({ onNavigateToBook }) {
  const services = [
    {
      title: "General Medicine",
      desc: "Routine physicals, preventive healthcare, and primary diagnosis.",
      icon: Stethoscope,
    },
    {
      title: "Cardiology",
      desc: "Heart care, ECG diagnostics, and hypertension management.",
      icon: HeartPulse,
    },
    {
      title: "Dermatology",
      desc: "Specialized skin, hair, and clinical dermatology consultations.",
      icon: UserCheck,
    },
    {
      title: "Pediatrics",
      desc: "Child healthcare, vaccinations, and developmental monitoring.",
      icon: Stethoscope,
    },
    {
      title: "Orthopedics",
      desc: "Joint, bone, fracture care, and rehabilitation therapy.",
      icon: Stethoscope,
    },
    {
      title: "Neurology",
      desc: "Neurological diagnosis, headache clinics, and recovery care.",
      icon: Stethoscope,
    },
  ];

  return (
    <div className="max-w-5xl space-y-6">
      <div>
        <h2 className="text-lg font-medium text-foreground">Hospital information</h2>
        <p className="mt-1 text-sm text-muted">
          Location, operating hours, emergency contact, and clinical departments at City Care Hospital
        </p>
      </div>

      {/* Main Hospital Contact & Location Card */}
      <div className="grid grid-cols-1 gap-6 rounded-2xl border border-border bg-card p-6 sm:p-8 lg:grid-cols-12">
        <div className="space-y-5 lg:col-span-7">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent text-white">
              <Building2 className="h-5 w-5" strokeWidth={1.5} aria-hidden="true" />
            </div>
            <div>
              <h3 className="text-lg font-medium text-foreground">City Care Hospital</h3>
              <p className="text-xs text-accent">NABH Accredited Multi-Speciality Medical Center</p>
            </div>
          </div>

          <p className="text-sm leading-relaxed text-text">
            City Care Hospital provides patient-centered care supported by diagnostic facilities and round-the-clock emergency medical teams.
          </p>

          <div className="space-y-3 border-t border-border pt-5 text-sm text-text">
            <div className="flex items-start gap-3">
              <MapPin className="mt-0.5 h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} aria-hidden="true" />
              <span>123, Health Street, New York, USA - 10001</span>
            </div>

            <div className="flex items-center gap-3">
              <Phone className="h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} aria-hidden="true" />
              <a href="tel:+12345678900" className="font-mono text-xs font-medium text-foreground hover:underline">
                +1 234 567 8900
              </a>
            </div>

            <div className="flex items-center gap-3">
              <Mail className="h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} aria-hidden="true" />
              <a href="mailto:info@citycarehospital.com" className="text-xs font-medium text-foreground hover:underline">
                info@citycarehospital.com
              </a>
            </div>

            <div className="flex items-start gap-3">
              <Clock className="mt-0.5 h-4 w-4 shrink-0 text-muted" strokeWidth={1.5} aria-hidden="true" />
              <div className="text-xs">
                <p className="font-medium text-foreground">Outpatient hours</p>
                <p className="mt-0.5 text-muted">Mon – Sat: 9:00 AM – 8:00 PM</p>
                <p className="text-muted">Sun: 10:00 AM – 2:00 PM</p>
              </div>
            </div>
          </div>

          <div className="pt-1">
            <button
              type="button"
              onClick={onNavigateToBook}
              className="inline-flex h-10 items-center gap-2 rounded-lg bg-accent px-4 text-sm font-medium text-white transition-colors hover:bg-[#09565e] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              <Calendar className="h-4 w-4" strokeWidth={1.5} aria-hidden="true" />
              <span>Book appointment</span>
            </button>
          </div>
        </div>

        {/* Emergency Card */}
        <div className="flex flex-col justify-between rounded-xl bg-surface-sidebar p-6 text-white lg:col-span-5">
          <div>
            <span className="inline-flex items-center gap-1.5 rounded-md border border-white/15 bg-white/10 px-2.5 py-1 text-xs font-medium text-[#7ED4BE]">
              <ShieldAlert className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
              24/7 Emergency Care
            </span>

            <h4 className="mt-4 text-lg font-medium">
              Immediate medical assistance
            </h4>
            <p className="mt-2 text-xs leading-relaxed text-[#C7D6D0]">
              Our emergency and trauma unit operates 24 hours a day with cardiologists, trauma surgeons, and ambulances on standby.
            </p>
          </div>

          <div className="mt-8 rounded-lg border border-white/10 bg-white/5 p-4">
            <p className="text-xs text-[#9AB3AA]">Emergency helpline</p>
            <p className="mt-1 font-mono text-lg font-medium tabular-nums text-white">
              1-800-CARE-911
            </p>
          </div>
        </div>
      </div>

      {/* Services Section */}
      <div className="space-y-4">
        <div>
          <h3 className="text-base font-medium text-foreground">Clinical departments</h3>
          <p className="text-xs text-muted">
            Medical specialties available for consultation
          </p>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {services.map((srv, idx) => {
            const Icon = srv.icon;
            return (
              <div
                key={idx}
                className="rounded-xl border border-border bg-card p-5"
              >
                <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-border bg-background text-accent">
                  <Icon className="h-[18px] w-[18px]" strokeWidth={1.5} aria-hidden="true" />
                </div>
                <h4 className="mt-3.5 text-sm font-medium text-foreground">
                  {srv.title}
                </h4>
                <p className="mt-1 text-xs leading-relaxed text-muted">
                  {srv.desc}
                </p>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

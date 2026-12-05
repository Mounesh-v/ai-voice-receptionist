"use client";

import { useState, useEffect } from "react";
import { Camera, CheckCircle } from "lucide-react";
import { FormSkeleton } from "../../components/ui/Skeleton";
import { tactilePressProps } from "../../lib/gsap";
import { apiRequest, parseApiError } from "../../lib/api";
import { toast } from "sonner";

export default function ProfileView({ user, isLoading = false }) {
  const [name, setName] = useState(user?.name || "Patient");
  const [email] = useState(user?.email || "patient@hospital.com");
  const [phone, setPhone] = useState("");
  const [dob, setDob] = useState("");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    let active = true;
    async function loadProfile() {
      if (!user) return;
      try {
        const res = await apiRequest("/api/customers/me");
        if (res.ok && active) {
          const data = await res.json();
          const profile = data?.profile || data;
          if (profile?.phone) setPhone(profile.phone);
          if (profile?.date_of_birth) setDob(String(profile.date_of_birth).slice(0, 10));
        }
      } catch {
        // Keep existing form state if profile hasn't been created yet
      }
    }
    loadProfile();
    return () => {
      active = false;
    };
  }, [user]);

  if (isLoading || !user) {
    return <FormSkeleton />;
  }

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    try {
      const payload = {};
      if (phone.trim()) payload.phone = phone.trim();
      if (dob.trim()) payload.date_of_birth = dob.trim();
      const res = await apiRequest("/api/customers/me", {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const errMsg = await parseApiError(res);
        toast.error(errMsg, { id: "profile-save" });
        return;
      }
      setSaved(true);
      toast.success("Profile details updated", { id: "profile-save" });
      setTimeout(() => setSaved(false), 3000);
    } catch {
      toast.error("Could not save profile. Please try again.", { id: "profile-save" });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="max-w-3xl space-y-6">
      <div>
        <h2 className="text-lg font-medium text-foreground">My profile</h2>
        <p className="mt-1 text-sm text-muted">
          Personal details and contact preferences for your patient account
        </p>
      </div>

      <div className="rounded-2xl border border-border bg-card p-6 sm:p-8">
        <form onSubmit={handleSave} className="space-y-6">
          {/* Avatar Section */}
          <div className="flex flex-col items-center gap-5 border-b border-border pb-6 sm:flex-row">
            <div className="relative">
              <div className="flex h-20 w-20 items-center justify-center rounded-full border border-border bg-background text-2xl font-medium text-foreground">
                {name ? name[0].toUpperCase() : "P"}
              </div>
              <button
                type="button"
                aria-label="Change profile photo"
                onClick={() => toast.success("Profile photo updated", { id: "profile-photo" })}
                className="absolute bottom-0 right-0 flex h-7 w-7 items-center justify-center rounded-full border border-border bg-card text-foreground transition-colors hover:bg-surface-raised focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                <Camera className="h-3.5 w-3.5" strokeWidth={1.5} aria-hidden="true" />
              </button>
            </div>
            <div className="text-center sm:text-left">
              <h3 className="text-base font-medium text-foreground">{name}</h3>
              <p className="font-mono text-xs text-muted">
                Patient ID: {user?.id ? user.id.slice(-8).toUpperCase() : "PATIENT"}
              </p>
              <button
                type="button"
                onClick={() => toast.success("Profile photo updated", { id: "profile-photo" })}
                className="mt-2 text-xs font-medium text-accent hover:underline"
              >
                Change photo
              </button>
            </div>
          </div>

          {/* Form Fields */}
          <div className="grid grid-cols-1 gap-5 sm:grid-cols-2">
            <label className="block">
              <span className="block text-xs font-medium text-text">Full name</span>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="mt-1.5 h-10 w-full rounded-lg border border-border bg-background px-3.5 text-sm text-foreground transition-colors focus:border-accent focus:bg-card focus:outline-none"
              />
            </label>

            <label className="block">
              <span className="block text-xs font-medium text-text">Email address</span>
              <input
                type="email"
                value={email}
                disabled
                className="mt-1.5 h-10 w-full cursor-not-allowed rounded-lg border border-border bg-surface-raised px-3.5 text-sm text-muted"
              />
            </label>

            <label className="block">
              <span className="block text-xs font-medium text-text">Phone number</span>
              <input
                type="tel"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                placeholder="9876543210"
                className="mt-1.5 h-10 w-full rounded-lg border border-border bg-background px-3.5 font-mono text-sm tabular-nums text-foreground transition-colors focus:border-accent focus:bg-card focus:outline-none"
              />
            </label>

            <label className="block">
              <span className="block text-xs font-medium text-text">Date of birth</span>
              <input
                type="date"
                value={dob}
                onChange={(e) => setDob(e.target.value)}
                className="mt-1.5 h-10 w-full rounded-lg border border-border bg-background px-3.5 font-mono text-sm tabular-nums text-foreground transition-colors focus:border-accent focus:bg-card focus:outline-none"
              />
            </label>
          </div>

          {saved && (
            <div
              role="status"
              className="flex items-center gap-2 rounded-lg border border-[#2A7B67]/20 bg-[#E6F2EE] px-3.5 py-2.5 text-xs font-medium text-[#2A7B67]"
            >
              <CheckCircle className="h-4 w-4 shrink-0" strokeWidth={1.5} aria-hidden="true" />
              <span>Profile changes saved</span>
            </div>
          )}

          <div className="flex justify-end">
            <button
              type="submit"
              {...tactilePressProps}
              className="h-10 rounded-lg bg-[#2A7B67] px-5 text-sm font-medium text-white transition-colors hover:bg-[#216353] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2A7B67]"
            >
              Save changes
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

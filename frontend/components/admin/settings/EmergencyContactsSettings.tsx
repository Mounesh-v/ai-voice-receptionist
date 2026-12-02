"use client";

import { useEffect, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  PhoneCall,
  Plus,
  Save,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { tactilePressProps } from "@/lib/gsap";
import { Skeleton } from "@/components/ui/Skeleton";

export type EmergencyContact = {
  id: string;
  label: string;
  department: string;
  phone: string;
  priority: number;
  is_active: boolean;
};

export function EmergencyContactsSettings() {
  const [contacts, setContacts] = useState<EmergencyContact[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api
      .get<{ contacts: EmergencyContact[] }>("/api/admin/emergency-contacts")
      .then((res) => {
        if (cancelled) return;
        setContacts(
          (res.contacts || []).map((c, idx) => ({
            ...c,
            priority: idx + 1,
          })),
        );
      })
      .catch((err) => {
        if (cancelled) return;
        toast.error(
          err instanceof Error ? err.message : "Could not load emergency contacts.",
          { id: "ec-load-error" },
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const reindex = (list: EmergencyContact[]) =>
    list.map((item, index) => ({ ...item, priority: index + 1 }));

  const updateField = (
    index: number,
    updates: Partial<EmergencyContact>,
  ) => {
    setContacts((current) =>
      current.map((item, idx) => (idx === index ? { ...item, ...updates } : item)),
    );
  };

  const moveContact = (index: number, direction: -1 | 1) => {
    const targetIndex = index + direction;
    if (targetIndex < 0 || targetIndex >= contacts.length) return;
    setContacts((current) => {
      const copy = [...current];
      const [moved] = copy.splice(index, 1);
      copy.splice(targetIndex, 0, moved);
      return reindex(copy);
    });
  };

  const addContact = () => {
    if (contacts.length >= 4) return;
    setContacts((current) =>
      reindex([
        ...current,
        {
          id: `ec-${Date.now()}`,
          label: "",
          department: "",
          phone: "",
          priority: current.length + 1,
          is_active: true,
        },
      ]),
    );
  };

  const removeContact = (index: number) => {
    if (contacts.length <= 1) {
      toast.warning("At least one emergency contact must remain configured.", {
        id: "ec-min-one",
      });
      return;
    }
    setContacts((current) => reindex(current.filter((_, idx) => idx !== index)));
  };

  const saveContacts = async () => {
    const cleaned = reindex(contacts).map((c) => ({
      ...c,
      label: c.label.trim(),
      department: c.department.trim() || "Emergency Care",
      phone: c.phone.trim(),
    }));

    if (cleaned.some((c) => !c.label || !c.phone)) {
      toast.error("Each emergency contact requires a label and phone number.", {
        id: "ec-validation",
      });
      return;
    }

    setSaving(true);
    try {
      const res = await api.put<{
        message: string;
        contacts: EmergencyContact[];
      }>("/api/admin/emergency-contacts", { contacts: cleaned });
      setContacts(reindex(res.contacts || cleaned));
      toast.success("Emergency contacts updated — AI Receptionist synced", {
        id: "ec-save-success",
      });
    } catch (err) {
      toast.error(
        err instanceof Error ? err.message : "Could not save emergency contacts.",
        { id: "ec-save-error" },
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <section
      aria-labelledby="emergency-contacts-heading"
      className="rounded-xl border border-[#E2E7E1] bg-[#FFFFFF] p-5 shadow-sm md:p-6"
      id="emergency-contacts"
    >
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[#E2E7E1] pb-4">
        <div className="flex items-start gap-3">
          <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-[#FDF1E8] text-[#D97736]">
            <ShieldAlert aria-hidden="true" size={20} strokeWidth={1.75} />
          </span>
          <div>
            <h2
              className="font-heading text-base font-semibold text-[#162420]"
              id="emergency-contacts-heading"
            >
              Emergency Escalation Contacts
            </h2>
            <p className="mt-1 text-xs text-[#5D6E68]">
              Configure up to 4 priority phone numbers spoken by the AI Voice Receptionist during emergencies or human handoffs.
            </p>
          </div>
        </div>

        <button
          className="inline-flex h-9 cursor-pointer items-center gap-1.5 rounded-lg border border-[#E2E7E1] bg-[#F7F8F5] px-3 text-xs font-medium text-[#162420] transition-colors hover:bg-[#EEF1EC] disabled:cursor-not-allowed disabled:opacity-50"
          disabled={loading || contacts.length >= 4}
          onClick={addContact}
          type="button"
        >
          <Plus aria-hidden="true" size={14} />
          Add contact ({contacts.length}/4)
        </button>
      </div>

      {loading ? (
        <div className="mt-4 space-y-3">
          {Array.from({ length: 3 }).map((_, idx) => (
            <div
              key={idx}
              className="rounded-xl border border-[#E2E7E1] bg-[#F7F8F5] p-4 space-y-3"
            >
              <div className="flex items-center justify-between">
                <Skeleton className="h-5 w-24 rounded-full" />
                <Skeleton className="h-6 w-20" />
              </div>
              <div className="grid gap-3 sm:grid-cols-3">
                <Skeleton className="h-10 w-full" />
                <Skeleton className="h-10 w-full" />
                <Skeleton className="h-10 w-full" />
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className="mt-4 space-y-3">
          {contacts.map((contact, index) => (
            <div
              key={contact.id}
              className="rounded-xl border border-[#E2E7E1] bg-[#F7F8F5] p-4 transition-colors"
            >
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="inline-flex items-center gap-1 rounded-full bg-[#FDF1E8] px-2.5 py-0.5 text-[11px] font-semibold text-[#D97736]">
                    Priority {index + 1}
                  </span>
                  <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs font-medium text-[#5D6E68]">
                    <input
                      checked={contact.is_active}
                      className="size-3.5 cursor-pointer accent-[#2A7B67]"
                      onChange={(e) =>
                        updateField(index, { is_active: e.target.checked })
                      }
                      type="checkbox"
                    />
                    Active
                  </label>
                </div>

                <div className="flex items-center gap-1">
                  <button
                    aria-label={`Move ${contact.label || "contact"} up`}
                    className="cursor-pointer rounded-md border border-[#E2E7E1] bg-white p-1.5 text-[#5D6E68] hover:bg-[#EEF1EC] hover:text-[#162420] disabled:cursor-not-allowed disabled:opacity-40"
                    disabled={index === 0}
                    onClick={() => moveContact(index, -1)}
                    type="button"
                  >
                    <ArrowUp aria-hidden="true" size={13} />
                  </button>
                  <button
                    aria-label={`Move ${contact.label || "contact"} down`}
                    className="cursor-pointer rounded-md border border-[#E2E7E1] bg-white p-1.5 text-[#5D6E68] hover:bg-[#EEF1EC] hover:text-[#162420] disabled:cursor-not-allowed disabled:opacity-40"
                    disabled={index === contacts.length - 1}
                    onClick={() => moveContact(index, 1)}
                    type="button"
                  >
                    <ArrowDown aria-hidden="true" size={13} />
                  </button>
                  <button
                    aria-label={`Remove ${contact.label || "contact"}`}
                    className="cursor-pointer rounded-md border border-[#E2E7E1] bg-white p-1.5 text-[#C2594A] hover:bg-[#FBECE9]"
                    onClick={() => removeContact(index)}
                    type="button"
                  >
                    <Trash2 aria-hidden="true" size={13} />
                  </button>
                </div>
              </div>

              <div className="grid gap-3 sm:grid-cols-3">
                <label className="block">
                  <span className="mb-1 block text-[11px] font-medium text-[#5D6E68]">
                    Contact Label
                  </span>
                  <input
                    className="h-9 w-full rounded-lg border border-[#E2E7E1] bg-white px-3 text-xs text-[#162420] outline-none focus:border-[#2A7B67]"
                    onChange={(e) =>
                      updateField(index, { label: e.target.value })
                    }
                    placeholder="e.g. 24/7 Emergency Desk"
                    type="text"
                    value={contact.label}
                  />
                </label>

                <label className="block">
                  <span className="mb-1 block text-[11px] font-medium text-[#5D6E68]">
                    Department / Role
                  </span>
                  <input
                    className="h-9 w-full rounded-lg border border-[#E2E7E1] bg-white px-3 text-xs text-[#162420] outline-none focus:border-[#2A7B67]"
                    onChange={(e) =>
                      updateField(index, { department: e.target.value })
                    }
                    placeholder="e.g. Emergency & Trauma"
                    type="text"
                    value={contact.department}
                  />
                </label>

                <label className="block">
                  <span className="mb-1 block text-[11px] font-medium text-[#5D6E68]">
                    Phone Number
                  </span>
                  <span className="relative block">
                    <PhoneCall
                      aria-hidden="true"
                      className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-[#5D6E68]"
                      size={13}
                    />
                    <input
                      className="h-9 w-full rounded-lg border border-[#E2E7E1] bg-white pl-8 pr-3 font-mono text-xs tabular-nums text-[#162420] outline-none focus:border-[#2A7B67]"
                      onChange={(e) =>
                        updateField(index, { phone: e.target.value })
                      }
                      placeholder="+91-80-4000-1111"
                      type="text"
                      value={contact.phone}
                    />
                  </span>
                </label>
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="mt-5 flex justify-end border-t border-[#E2E7E1] pt-4">
        <button
          className="inline-flex h-10 cursor-pointer items-center gap-2 rounded-lg bg-[#2A7B67] px-4 text-sm font-medium text-white transition-colors hover:bg-[#216353] disabled:cursor-not-allowed disabled:opacity-50"
          disabled={loading || saving}
          onClick={() => void saveContacts()}
          type="button"
          {...tactilePressProps}
        >
          <Save aria-hidden="true" size={16} />
          {saving ? "Saving..." : "Save Emergency Contacts"}
        </button>
      </div>
    </section>
  );
}

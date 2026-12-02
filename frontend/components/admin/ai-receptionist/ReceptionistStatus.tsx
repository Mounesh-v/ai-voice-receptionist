import { Activity, Clock3, Headset, PhoneCall } from "lucide-react";

export type ReceptionistServiceStatus = {
  online: boolean;
  voiceConfigured: boolean;
  ragConfigured: boolean;
  callsHandled: number;
  lastActivity: string | null;
};

function formatLastActivity(value: string | null) {
  if (!value) return "No sessions yet";
  const dt = new Date(value);
  if (Number.isNaN(dt.getTime())) return value;
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  }).format(dt);
}

export function ReceptionistStatus({
  status,
}: {
  status: ReceptionistServiceStatus;
}) {
  const statusDetails = [
    {
      label: "Voice assistant",
      value: status.voiceConfigured ? "Sarvam STT/TTS + Groq" : "Text / LLM only",
      icon: Headset,
    },
    {
      label: "Calls handled",
      value: status.callsHandled.toLocaleString(),
      icon: PhoneCall,
    },
    {
      label: "Last activity",
      value: formatLastActivity(status.lastActivity),
      icon: Activity,
    },
    {
      label: "Knowledge base RAG",
      value: status.ragConfigured ? "Connected (Qdrant)" : "Not configured",
      icon: Clock3,
    },
  ];

  return (
    <section
      aria-label="AI receptionist operational status"
      className="rounded-lg border border-border bg-card p-5 shadow-sm"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-text">Receptionist status</h2>
          <p className="mt-1 text-xs text-muted">Live backend service status</p>
        </div>
        <span
          className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${
            status.online
              ? "border-[#2A7B67]/20 bg-[#E6F2EE] text-[#2A7B67]"
              : "border-[#D97736]/20 bg-[#FDF1E8] text-[#D97736]"
          }`}
        >
          <span
            aria-hidden="true"
            className={`size-1.5 rounded-full ${
              status.online ? "bg-[#2A7B67]" : "bg-[#D97736]"
            }`}
          />
          {status.online ? "Online" : "Offline"}
        </span>
      </div>
      <div className="mt-4 rounded-md border border-[#2A7B67]/20 bg-[#E6F2EE] px-3 py-2.5 text-xs leading-5 text-[#162420]">
        {status.voiceConfigured
          ? "Live WebSocket voice & chat receptionist is configured and recording conversations."
          : "AI receptionist service status synced from backend configuration."}
      </div>
      <dl className="mt-4 divide-y divide-border">
        {statusDetails.map((detail) => {
          const Icon = detail.icon;
          return (
            <div className="flex items-center gap-3 py-3 first:pt-0 last:pb-0" key={detail.label}>
              <Icon aria-hidden="true" className="shrink-0 text-muted" size={16} />
              <dt className="min-w-0 flex-1 text-xs text-muted">{detail.label}</dt>
              <dd className="text-right text-xs font-medium text-text">{detail.value}</dd>
            </div>
          );
        })}
      </dl>
    </section>
  );
}

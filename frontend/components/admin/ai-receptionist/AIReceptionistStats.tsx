import {
  Activity,
  CalendarCheck2,
  CircleCheck,
  Clock3,
  PhoneCall,
  PhoneMissed,
} from "lucide-react";
import { AnimatedCounter } from "@/components/ui/AnimatedCounter";

export type AIStatsSummary = {
  totalCalls: number;
  successfulCalls: number;
  missedCalls: number;
  appointmentsBooked: number;
  avgDurationSeconds: number;
  conversionPercent: number;
};

function formatAvgDuration(seconds: number) {
  if (!seconds) return "0m 00s";
  const mins = Math.floor(seconds / 60);
  const secs = Math.round(seconds % 60);
  return `${mins}m ${String(secs).padStart(2, "0")}s`;
}

export function AIReceptionistStats({
  stats: summary,
}: {
  stats: AIStatsSummary;
}) {
  const stats = [
    {
      label: "Total Calls",
      value: summary.totalCalls.toLocaleString(),
      comparison: "Recorded voice & chat sessions",
      icon: PhoneCall,
      tone: "bg-[#E6F2EE] text-[#2A7B67]",
    },
    {
      label: "Successful Calls",
      value: summary.successfulCalls.toLocaleString(),
      comparison: summary.totalCalls
        ? `${Math.round((summary.successfulCalls / summary.totalCalls) * 100)}% completion rate`
        : "No sessions yet",
      icon: CircleCheck,
      tone: "bg-[#E6F2EE] text-[#2A7B67]",
    },
    {
      label: "Missed Calls",
      value: summary.missedCalls.toLocaleString(),
      comparison: "Unanswered or failed turns",
      icon: PhoneMissed,
      tone: "bg-[#FDF1E8] text-[#D97736]",
    },
    {
      label: "Appointments Booked",
      value: summary.appointmentsBooked.toLocaleString(),
      comparison: `${summary.conversionPercent.toFixed(1)}% conversion rate`,
      icon: CalendarCheck2,
      tone: "bg-[#E6F2EE] text-[#2A7B67]",
    },
    {
      label: "Average Call Duration",
      value: formatAvgDuration(summary.avgDurationSeconds),
      comparison: "Per recorded session",
      icon: Clock3,
      tone: "bg-[#E6F2EE] text-[#2A7B67]",
    },
  ];
  return (
    <section
      aria-label="AI receptionist overview"
      className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-5"
    >
      {stats.map((stat) => {
        const Icon = stat.icon;
        return (
          <article
            data-motion="card"
            className="flex items-start gap-3 rounded-lg border border-border bg-card p-4"
            key={stat.label}
          >
            <span
              className={`flex size-10 shrink-0 items-center justify-center rounded-md ${stat.tone}`}
            >
              <Icon aria-hidden="true" size={19} strokeWidth={1.5} />
            </span>
            <div className="min-w-0">
              <p className="text-xs font-medium text-muted">{stat.label}</p>
              <p className="mt-1 font-heading text-2xl font-semibold tabular-nums text-primary">
                <AnimatedCounter value={stat.value} />
              </p>
              <p className="mt-1 flex items-center gap-1 text-[11px] text-muted">
                <Activity aria-hidden="true" className="shrink-0 text-secondary" size={13} />
                {stat.comparison}
              </p>
            </div>
          </article>
        );
      })}
    </section>
  );
}

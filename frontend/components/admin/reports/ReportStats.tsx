import {
  CalendarCheck2,
  PhoneCall,
  Stethoscope,
  UsersRound,
  TrendingUp,
} from "lucide-react";
import { AnimatedCounter } from "@/components/ui/AnimatedCounter";

export type ReportStatsSummary = {
  totalAppointments: number;
  totalPatients: number;
  totalDoctors: number;
  aiCallsHandled: number;
};

export function ReportStats({
  stats,
}: {
  stats: ReportStatsSummary;
}) {
  const reportStats = [
    {
      label: "Total Appointments",
      value: stats.totalAppointments.toLocaleString(),
      change: "Live",
      comparison: "across all records",
      icon: CalendarCheck2,
    },
    {
      label: "Total Patients",
      value: stats.totalPatients.toLocaleString(),
      change: "Live",
      comparison: "registered patients",
      icon: UsersRound,
    },
    {
      label: "Total Doctors",
      value: stats.totalDoctors.toLocaleString(),
      change: "Live",
      comparison: "in directory",
      icon: Stethoscope,
    },
    {
      label: "AI Calls Handled",
      value: stats.aiCallsHandled.toLocaleString(),
      change: "Live",
      comparison: "recorded conversations",
      icon: PhoneCall,
    },
  ];
  return (
    <section
      aria-label="Reports overview statistics"
      className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4"
    >
      {reportStats.map((stat) => {
        const Icon = stat.icon;
        return (
          <article
            className="rounded-lg border border-border bg-card p-5"
            key={stat.label}
          >
            <div className="flex items-start justify-between gap-3">
              <span className="flex size-10 items-center justify-center rounded-md bg-accent/10 text-accent">
                <Icon aria-hidden="true" size={19} strokeWidth={1.5} />
              </span>
              <span className="inline-flex items-center gap-1 text-xs font-medium text-[#2A7B67]">
                <TrendingUp aria-hidden="true" size={14} strokeWidth={1.5} />
                {stat.change}
              </span>
            </div>
            <p className="mt-4 text-xs font-medium text-muted">{stat.label}</p>
            <p className="mt-1 font-heading text-2xl font-semibold tabular-nums text-primary">
              <AnimatedCounter value={stat.value} />
            </p>
            <p className="mt-1 text-[11px] text-muted">{stat.comparison}</p>
          </article>
        );
      })}
    </section>
  );
}

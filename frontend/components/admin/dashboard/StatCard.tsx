import type { LucideIcon } from "lucide-react";
import { AnimatedCounter } from "@/components/ui/AnimatedCounter";

type StatCardProps = {
  label: string;
  value: string;
  comparison: string;
  comparisonDetail: string;
  tone: "positive" | "warning";
  icon: LucideIcon;
};

export function StatCard({
  label,
  value,
  comparison,
  comparisonDetail,
  tone,
  icon: Icon,
}: StatCardProps) {
  return (
    <article data-motion="card" className="rounded-lg border border-border bg-card p-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-sm font-medium text-muted">{label}</p>
          <p className="mt-2 font-heading text-3xl font-semibold tabular-nums text-primary">
            <AnimatedCounter value={value} />
          </p>
        </div>
        <span
          className={`flex size-10 shrink-0 items-center justify-center rounded-lg ${
            tone === "positive"
              ? "bg-[#E6F2EE] text-[#2A7B67]"
              : "bg-[#FDF1E8] text-[#D97736]"
          }`}
        >
          <Icon aria-hidden="true" size={20} strokeWidth={1.5} />
        </span>
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-xs">
        <span
          className={`font-semibold ${
            tone === "positive" ? "text-[#2A7B67]" : "text-[#D97736]"
          }`}
        >
          {comparison}
        </span>
        <span className="text-muted">{comparisonDetail}</span>
      </div>
    </article>
  );
}

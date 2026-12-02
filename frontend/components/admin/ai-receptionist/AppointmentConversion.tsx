import { CalendarCheck2, TrendingUp } from "lucide-react";
import { AnimatedCounter } from "@/components/ui/AnimatedCounter";

export function AppointmentConversion({
  conversionPercent,
  bookings,
  totalCalls,
}: {
  conversionPercent: number;
  bookings: number;
  totalCalls: number;
}) {
  const clamped = Math.max(0, Math.min(100, conversionPercent));

  return (
    <section
      aria-label="Appointment conversion"
      className="rounded-lg border border-border bg-card p-5 shadow-sm"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-text">Appointment conversion</h2>
          <p className="mt-1 text-xs text-muted">Calls resulting in a booking</p>
        </div>
        <span className="flex size-9 items-center justify-center rounded-md bg-teal-50 text-secondary">
          <CalendarCheck2 aria-hidden="true" size={18} />
        </span>
      </div>
      <div className="mt-5 flex items-end gap-2">
        <p className="font-heading text-3xl font-semibold tabular-nums text-primary">
          <AnimatedCounter value={Number(conversionPercent.toFixed(1))} decimals={1} suffix="%" />
        </p>
        <p className="pb-1 text-xs text-muted">{bookings.toLocaleString()} bookings</p>
      </div>
      <div
        aria-label={`${conversionPercent.toFixed(1)}% of calls resulted in a booking`}
        aria-valuemax={100}
        aria-valuemin={0}
        aria-valuenow={conversionPercent}
        className="mt-3 h-2 overflow-hidden rounded-full bg-[#EEF1EC]"
        role="progressbar"
      >
        <div
          className="h-full rounded-full bg-[#2A7B67] transition-[width]"
          style={{ width: `${clamped}%` }}
        />
      </div>
      <p className="mt-3 flex items-center gap-1.5 text-xs text-[#2A7B67]">
        <TrendingUp aria-hidden="true" size={14} />
        {totalCalls > 0
          ? `${bookings} of ${totalCalls} sessions resulted in a booking`
          : "No call sessions recorded in this period"}
      </p>
    </section>
  );
}

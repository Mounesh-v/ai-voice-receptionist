"use client";

import {
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
} from "recharts";
import {
  type AppointmentRange,
} from "@/data/dashboard";

type StatusPoint = {
  name: "Completed" | "Pending" | "Cancelled";
  value: number;
  color: string;
};

export function AppointmentStatusChart({
  range,
  data,
}: {
  range: AppointmentRange;
  data?: StatusPoint[];
}) {
  const chartData = data ?? [];
  return (
    <section
      aria-label="Appointment status summary"
      className="rounded-lg border border-border bg-card p-5"
    >
      <div className="mb-1">
        <h3 className="text-base font-semibold text-text">Appointment status</h3>
        <p className="mt-1 text-xs text-muted">
          Status breakdown for the selected period
        </p>
      </div>
      <div className="h-[280px] w-full">
        <ResponsiveContainer height="100%" width="100%">
          <PieChart>
            <Pie
              data={chartData}
              dataKey="value"
              nameKey="name"
              cx="50%"
              cy="46%"
              innerRadius={56}
              outerRadius={88}
              paddingAngle={3}
              stroke="none"
            >
              {chartData.map((item) => (
                <Cell key={item.name} fill={item.color} />
              ))}
            </Pie>
            <Tooltip
              contentStyle={{
                border: "1px solid rgba(17, 27, 39, 0.09)",
                borderRadius: 8,
                color: "#111b27",
                fontSize: 12,
              }}
            />
            <Legend
              iconType="circle"
              wrapperStyle={{ fontSize: 12 }}
            />
          </PieChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

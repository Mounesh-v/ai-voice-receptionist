import {
  ChartSkeleton,
  StatCardSkeleton,
  TableSkeleton,
} from "@/components/ui/Skeleton";

export default function AdminDashboardLoading() {
  return (
    <div className="space-y-6">
      <StatCardSkeleton count={4} />
      <div className="grid gap-6 xl:grid-cols-2">
        <ChartSkeleton heightClass="h-64" />
        <ChartSkeleton heightClass="h-64" />
      </div>
      <TableSkeleton rows={5} showAvatar={false} />
    </div>
  );
}

import { ChartSkeleton, StatCardSkeleton } from "@/components/ui/Skeleton";

export default function AIReceptionistLoading() {
  return (
    <div className="space-y-6">
      <StatCardSkeleton count={4} />
      <div className="grid gap-5 xl:grid-cols-2">
        <ChartSkeleton heightClass="h-64" />
        <ChartSkeleton heightClass="h-64" />
      </div>
    </div>
  );
}

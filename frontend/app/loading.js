import { DashboardSkeleton } from "@/components/ui/Skeleton";

export default function Loading() {
  return (
    <div className="min-h-screen bg-[#F7F8F5] p-5 sm:p-8">
      <div className="mx-auto max-w-[1440px]">
        <DashboardSkeleton />
      </div>
    </div>
  );
}

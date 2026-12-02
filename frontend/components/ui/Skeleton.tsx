import type { HTMLAttributes } from "react";

type SkeletonProps = HTMLAttributes<HTMLDivElement>;

export function Skeleton({ className = "", ...props }: SkeletonProps) {
  return (
    <div
      aria-hidden="true"
      className={`animate-pulse rounded-lg bg-[#EEF1EC] ${className}`}
      {...props}
    />
  );
}

export function StatCardSkeleton({ count = 4 }: { count?: number }) {
  return (
    <div className="grid gap-4 sm:grid-cols-2 2xl:grid-cols-4">
      {Array.from({ length: count }).map((_, idx) => (
        <div
          key={idx}
          className="rounded-xl border border-[#E2E7E1] bg-white p-5"
        >
          <div className="flex items-start justify-between gap-3">
            <div className="space-y-2.5">
              <Skeleton className="h-3.5 w-24" />
              <Skeleton className="h-8 w-16" />
            </div>
            <Skeleton className="size-10 shrink-0 rounded-lg" />
          </div>
          <Skeleton className="mt-4 h-3 w-32" />
        </div>
      ))}
    </div>
  );
}

export function TableSkeleton({
  rows = 6,
  showAvatar = true,
}: {
  rows?: number;
  showAvatar?: boolean;
}) {
  return (
    <div className="overflow-hidden rounded-xl border border-[#E2E7E1] bg-white">
      <div className="flex items-center justify-between border-b border-[#E2E7E1] px-5 py-4">
        <div className="space-y-2">
          <Skeleton className="h-4 w-40" />
          <Skeleton className="h-3 w-24" />
        </div>
        <Skeleton className="h-9 w-28" />
      </div>
      <div className="divide-y divide-[#E2E7E1]">
        {Array.from({ length: rows }).map((_, idx) => (
          <div key={idx} className="flex items-center gap-4 px-5 py-3.5">
            {showAvatar && <Skeleton className="size-9 shrink-0 rounded-full" />}
            <div className="min-w-0 flex-1 space-y-2">
              <Skeleton className="h-3.5 w-44 max-w-full" />
              <Skeleton className="h-3 w-28" />
            </div>
            <Skeleton className="hidden h-3.5 w-24 sm:block" />
            <Skeleton className="hidden h-3.5 w-20 md:block" />
            <Skeleton className="h-6 w-20 rounded-full" />
            <Skeleton className="h-8 w-16 rounded-md" />
          </div>
        ))}
      </div>
    </div>
  );
}

export function ChartSkeleton({ heightClass = "h-64" }: { heightClass?: string }) {
  return (
    <div className="rounded-xl border border-[#E2E7E1] bg-white p-5">
      <div className="mb-4 flex items-center justify-between gap-3">
        <div className="space-y-2">
          <Skeleton className="h-4 w-40" />
          <Skeleton className="h-3 w-52" />
        </div>
        <Skeleton className="h-6 w-20 rounded-md" />
      </div>
      <Skeleton className={`${heightClass} w-full rounded-xl`} />
    </div>
  );
}

export function FormSkeleton() {
  return (
    <div className="max-w-3xl space-y-6">
      <div className="space-y-2">
        <Skeleton className="h-5 w-36" />
        <Skeleton className="h-3.5 w-64" />
      </div>
      <div className="rounded-2xl border border-[#E2E7E1] bg-white p-6 sm:p-8">
        <div className="flex items-center gap-4 border-b border-[#E2E7E1] pb-6">
          <Skeleton className="size-12 shrink-0 rounded-full" />
          <div className="space-y-2">
            <Skeleton className="h-4 w-36" />
            <Skeleton className="h-3 w-48" />
          </div>
        </div>
        <div className="mt-6 grid grid-cols-1 gap-5 sm:grid-cols-2">
          {Array.from({ length: 4 }).map((_, idx) => (
            <div key={idx} className="space-y-2">
              <Skeleton className="h-3.5 w-24" />
              <Skeleton className="h-10 w-full rounded-lg" />
            </div>
          ))}
        </div>
        <div className="mt-6 flex justify-end border-t border-[#E2E7E1] pt-5">
          <Skeleton className="h-10 w-32 rounded-lg" />
        </div>
      </div>
    </div>
  );
}

export function DashboardSkeleton() {
  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-6 rounded-2xl border border-[#E2E7E1] bg-white p-6 sm:flex-row sm:items-center sm:justify-between sm:p-8">
        <div className="max-w-xl flex-1 space-y-3">
          <Skeleton className="h-3.5 w-44" />
          <Skeleton className="h-8 w-64 max-w-full" />
          <Skeleton className="h-4 w-96 max-w-full" />
          <div className="flex gap-3 pt-2">
            <Skeleton className="h-10 w-48 rounded-lg" />
            <Skeleton className="h-10 w-40 rounded-lg" />
          </div>
        </div>
        <div className="grid grid-cols-2 gap-3 sm:w-64">
          <div className="rounded-xl border border-[#E2E7E1] bg-[#F7F8F5] p-4 space-y-2">
            <Skeleton className="h-3 w-16" />
            <Skeleton className="h-7 w-10" />
          </div>
          <div className="rounded-xl border border-[#E2E7E1] bg-[#F7F8F5] p-4 space-y-2">
            <Skeleton className="h-3 w-16" />
            <Skeleton className="h-7 w-10" />
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <TableSkeleton rows={3} showAvatar={false} />
        <TableSkeleton rows={3} showAvatar={false} />
      </div>
    </div>
  );
}

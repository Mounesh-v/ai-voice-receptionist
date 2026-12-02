import { StatCardSkeleton, TableSkeleton } from "@/components/ui/Skeleton";

export default function KnowledgeBaseLoading() {
  return (
    <div className="space-y-6">
      <StatCardSkeleton count={4} />
      <TableSkeleton rows={6} showAvatar={false} />
    </div>
  );
}

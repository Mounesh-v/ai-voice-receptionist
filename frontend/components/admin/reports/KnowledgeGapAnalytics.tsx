"use client";

import { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, HelpCircle, RotateCcw } from "lucide-react";
import { api } from "@/lib/api";

type KnowledgeGapItem = {
  gap_id: string;
  latest_question: string;
  ai_reply_sample: string;
  count: number;
  language: string;
  status: "open" | "resolved";
  first_asked_at?: string;
  last_asked_at?: string;
};

type KnowledgeGapsResponse = {
  gaps: KnowledgeGapItem[];
  summary: {
    total_open: number;
    total_resolved: number;
    total_hits: number;
  };
};

export function KnowledgeGapAnalytics() {
  const [gaps, setGaps] = useState<KnowledgeGapItem[]>([]);
  const [summary, setSummary] = useState({
    total_open: 0,
    total_resolved: 0,
    total_hits: 0,
  });
  const [filter, setFilter] = useState<"all" | "open" | "resolved">("open");
  const [loading, setLoading] = useState(true);
  const [updatingId, setUpdatingId] = useState<string | null>(null);

  const loadGaps = async () => {
    try {
      const res = await api.get<KnowledgeGapsResponse>("/api/admin/knowledge-gaps?limit=50");
      setGaps(res.gaps || []);
      setSummary(res.summary || { total_open: 0, total_resolved: 0, total_hits: 0 });
    } catch {
      setGaps([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadGaps();
  }, []);

  const toggleStatus = async (gap: KnowledgeGapItem) => {
    const nextStatus = gap.status === "resolved" ? "open" : "resolved";
    setUpdatingId(gap.gap_id);
    try {
      await api.patch(`/api/admin/knowledge-gaps/${gap.gap_id}`, {
        status: nextStatus,
      });
      await loadGaps();
    } finally {
      setUpdatingId(null);
    }
  };

  const visibleGaps = gaps.filter((g) =>
    filter === "all" ? true : g.status === filter,
  );

  return (
    <section className="rounded-lg border border-border bg-card p-6 shadow-xs">
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-border pb-4">
        <div>
          <div className="flex items-center gap-2">
            <HelpCircle aria-hidden="true" className="text-amber-600" size={18} />
            <h2 className="text-lg font-semibold text-primary">
              Knowledge Gap Analytics
            </h2>
          </div>
          <p className="mt-1 text-sm text-muted">
            Caller questions the AI could not answer yet — add these to Hospital
            Info or Knowledge Base PDFs, then mark resolved.
          </p>
        </div>

        <div className="flex items-center gap-2">
          {(["open", "resolved", "all"] as const).map((tab) => (
            <button
              className={`h-8 rounded-md px-3 text-xs font-medium capitalize transition-colors ${
                filter === tab
                  ? "bg-primary text-white"
                  : "border border-border bg-background text-text hover:bg-muted/10"
              }`}
              key={tab}
              onClick={() => setFilter(tab)}
              type="button"
            >
              {tab}
            </button>
          ))}
        </div>
      </div>

      <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="rounded-md border border-border bg-background p-3">
          <p className="text-xs font-medium text-muted">Open Gaps</p>
          <p className="mt-1 text-2xl font-semibold text-amber-700">
            {summary.total_open}
          </p>
        </div>
        <div className="rounded-md border border-border bg-background p-3">
          <p className="text-xs font-medium text-muted">Unanswered Hits</p>
          <p className="mt-1 text-2xl font-semibold text-primary">
            {summary.total_hits}
          </p>
        </div>
        <div className="rounded-md border border-border bg-background p-3">
          <p className="text-xs font-medium text-muted">Resolved Gaps</p>
          <p className="mt-1 text-2xl font-semibold text-emerald-700">
            {summary.total_resolved}
          </p>
        </div>
      </div>

      {loading ? (
        <p className="mt-6 text-center text-sm text-muted">
          Loading knowledge gaps...
        </p>
      ) : visibleGaps.length === 0 ? (
        <div className="mt-6 flex flex-col items-center justify-center rounded-md border border-dashed border-border py-8 text-center">
          <CheckCircle2 aria-hidden="true" className="text-emerald-600" size={24} />
          <p className="mt-2 text-sm font-medium text-text">
            No {filter === "all" ? "" : filter} knowledge gaps recorded
          </p>
          <p className="mt-1 text-xs text-muted">
            When callers ask questions outside your Knowledge Base, they will
            appear here automatically.
          </p>
        </div>
      ) : (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-border text-xs font-medium text-muted">
                <th className="py-2.5 pr-4">Caller Question</th>
                <th className="px-3 py-2.5 text-center">Asked</th>
                <th className="px-3 py-2.5">Language</th>
                <th className="px-3 py-2.5">Status</th>
                <th className="py-2.5 pl-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {visibleGaps.map((gap) => (
                <tr className="hover:bg-background/60" key={gap.gap_id}>
                  <td className="py-3 pr-4">
                    <p className="font-medium text-text">{gap.latest_question}</p>
                    {gap.ai_reply_sample && (
                      <p className="mt-0.5 line-clamp-1 text-xs text-muted">
                        AI replied: {gap.ai_reply_sample}
                      </p>
                    )}
                  </td>
                  <td className="px-3 py-3 text-center font-mono text-xs font-semibold text-primary">
                    {gap.count}x
                  </td>
                  <td className="px-3 py-3 text-xs text-muted">{gap.language}</td>
                  <td className="px-3 py-3">
                    <span
                      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${
                        gap.status === "resolved"
                          ? "bg-emerald-50 text-emerald-700"
                          : "bg-amber-50 text-amber-800"
                      }`}
                    >
                      {gap.status === "resolved" ? (
                        <CheckCircle2 aria-hidden="true" size={12} />
                      ) : (
                        <AlertCircle aria-hidden="true" size={12} />
                      )}
                      {gap.status}
                    </span>
                  </td>
                  <td className="py-3 pl-3 text-right">
                    <button
                      className="inline-flex h-7 items-center gap-1 rounded-md border border-border px-2.5 text-xs font-medium text-text transition-colors hover:bg-background disabled:opacity-50"
                      disabled={updatingId === gap.gap_id}
                      onClick={() => toggleStatus(gap)}
                      type="button"
                    >
                      {gap.status === "resolved" ? (
                        <>
                          <RotateCcw aria-hidden="true" size={12} />
                          Re-open
                        </>
                      ) : (
                        <>
                          <CheckCircle2 aria-hidden="true" size={12} />
                          Resolve
                        </>
                      )}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

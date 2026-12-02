"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ChevronRight, House } from "lucide-react";
import { api } from "@/lib/api";
import { AppointmentConversion } from "@/components/admin/ai-receptionist/AppointmentConversion";
import {
  AIReceptionistStats,
  type AIStatsSummary,
} from "@/components/admin/ai-receptionist/AIReceptionistStats";
import { CallAnalytics } from "@/components/admin/ai-receptionist/CallAnalytics";
import { CallDetailsPanel } from "@/components/admin/ai-receptionist/CallDetailsPanel";
import { CallFilters } from "@/components/admin/ai-receptionist/CallFilters";
import { CallHistoryTable } from "@/components/admin/ai-receptionist/CallHistoryTable";
import { ChartSkeleton, StatCardSkeleton, TableSkeleton } from "@/components/ui/Skeleton";
import {
  ReceptionistStatus,
  type ReceptionistServiceStatus,
} from "@/components/admin/ai-receptionist/ReceptionistStatus";
import type {
  CallDateRange,
  CallFiltersState,
  CallOutcomePoint,
  CallRecord,
  CallSortKey,
  CallVolumePoint,
  SortOrder,
} from "@/types/call";

const pageSize = 8;

const defaultFilters: CallFiltersState = {
  search: "",
  dateFrom: "",
  dateTo: "",
  status: "All",
  purpose: "All",
};

const emptyStats: AIStatsSummary = {
  totalCalls: 0,
  successfulCalls: 0,
  missedCalls: 0,
  appointmentsBooked: 0,
  avgDurationSeconds: 0,
  conversionPercent: 0,
};

const emptyServiceStatus: ReceptionistServiceStatus = {
  online: true,
  voiceConfigured: false,
  ragConfigured: false,
  callsHandled: 0,
  lastActivity: null,
};

type BackendAIReceptionistResponse = {
  range: CallDateRange;
  stats: AIStatsSummary;
  volume: CallVolumePoint[];
  outcomes: CallOutcomePoint[];
  status: ReceptionistServiceStatus;
  calls: CallRecord[];
};

export function AIReceptionistManagement() {
  const [range, setRange] = useState<CallDateRange>("7d");
  const [calls, setCalls] = useState<CallRecord[]>([]);
  const [stats, setStats] = useState<AIStatsSummary>(emptyStats);
  const [volume, setVolume] = useState<CallVolumePoint[]>([]);
  const [outcomes, setOutcomes] = useState<CallOutcomePoint[]>([]);
  const [serviceStatus, setServiceStatus] =
    useState<ReceptionistServiceStatus>(emptyServiceStatus);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [filters, setFilters] = useState<CallFiltersState>(defaultFilters);
  const [sortKey, setSortKey] = useState<CallSortKey>("dateTime");
  const [sortOrder, setSortOrder] = useState<SortOrder>("desc");
  const [currentPage, setCurrentPage] = useState(1);
  const [selectedCall, setSelectedCall] = useState<CallRecord | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .get<BackendAIReceptionistResponse>(
        `/api/admin/ai-receptionist?range=${range}`,
      )
      .then((res) => {
        if (cancelled) return;
        setStats(res.stats || emptyStats);
        setVolume(res.volume || []);
        setOutcomes(res.outcomes || []);
        setServiceStatus(res.status || emptyServiceStatus);
        setCalls(res.calls || []);
        setLoadError("");
        setLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        setLoadError(
          err instanceof Error
            ? err.message
            : "Could not load AI receptionist data.",
        );
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [range]);

  const filteredCalls = useMemo(() => {
    const query = filters.search.trim().toLowerCase();
    return calls
      .filter((call) => {
        const matchesSearch =
          !query ||
          call.patientName.toLowerCase().includes(query) ||
          call.id.toLowerCase().includes(query);
        const matchesDate =
          (!filters.dateFrom || call.date >= filters.dateFrom) &&
          (!filters.dateTo || call.date <= filters.dateTo);
        const matchesStatus = filters.status === "All" || call.status === filters.status;
        const matchesPurpose = filters.purpose === "All" || call.purpose === filters.purpose;
        return matchesSearch && matchesDate && matchesStatus && matchesPurpose;
      })
      .sort((first, second) => {
        let comparison = 0;
        if (sortKey === "dateTime") {
          comparison = `${first.date}T${first.time}`.localeCompare(`${second.date}T${second.time}`);
        } else if (sortKey === "durationSeconds") {
          comparison = first.durationSeconds - second.durationSeconds;
        } else {
          comparison = first.patientName.localeCompare(second.patientName);
        }
        return sortOrder === "asc" ? comparison : -comparison;
      });
  }, [calls, filters, sortKey, sortOrder]);

  const pageCount = Math.max(1, Math.ceil(filteredCalls.length / pageSize));
  const visiblePage = Math.min(currentPage, pageCount);
  const pageCalls = filteredCalls.slice((visiblePage - 1) * pageSize, visiblePage * pageSize);

  const updateFilters = (updates: Partial<CallFiltersState>) => {
    setFilters((current) => ({ ...current, ...updates }));
    setCurrentPage(1);
  };

  const resetFilters = () => {
    setFilters(defaultFilters);
    setCurrentPage(1);
  };

  const changeSort = (key: CallSortKey) => {
    if (key === sortKey) {
      setSortOrder((current) => (current === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortOrder("asc");
    }
  };

  return (
    <div className="space-y-6">
      <header className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <nav aria-label="Breadcrumb" className="mb-2 flex items-center gap-1.5">
            <Link
              className="inline-flex items-center gap-1 text-xs text-muted transition-colors hover:text-secondary"
              href="/admin/dashboard"
            >
              <House aria-hidden="true" size={13} />
              Dashboard
            </Link>
            <ChevronRight aria-hidden="true" className="text-muted" size={13} />
            <span aria-current="page" className="text-xs font-medium text-text">
              AI Receptionist
            </span>
          </nav>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-2xl font-semibold text-primary">
              AI receptionist
            </h1>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium ${
                serviceStatus.online
                  ? "border-[#2A7B67]/20 bg-[#E6F2EE] text-[#2A7B67]"
                  : "border-[#D97736]/20 bg-[#FDF1E8] text-[#D97736]"
              }`}
            >
              <span
                aria-hidden="true"
                className={`size-1.5 rounded-full ${
                  serviceStatus.online ? "bg-[#2A7B67]" : "bg-[#D97736]"
                }`}
              />
              {serviceStatus.online ? "Online · Live" : "Offline"}
            </span>
          </div>
          <p className="mt-1 text-sm text-muted">
            Monitor AI voice interactions and automated appointment activities.
          </p>
        </div>
        <label className="flex flex-col gap-1.5 self-start text-xs font-medium text-muted sm:self-auto">
          Analytics date range
          <select
            aria-label="Analytics date range"
            className="h-10 min-w-36 rounded-md border border-border bg-card px-3 text-sm text-text outline-none focus:border-secondary"
            onChange={(event) => {
              setLoading(true);
              setLoadError("");
              setRange(event.target.value as CallDateRange);
            }}
            value={range}
          >
            <option value="7d">Last 7 days</option>
            <option value="30d">Last 30 days</option>
            <option value="90d">Last 90 days</option>
          </select>
        </label>
      </header>

      {loadError && (
        <p
          className="rounded-md border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
          role="alert"
        >
          {loadError}
        </p>
      )}
      {loading ? (
        <div className="space-y-6">
          <StatCardSkeleton count={4} />
          <div className="grid gap-5 xl:grid-cols-2">
            <ChartSkeleton heightClass="h-64" />
            <ChartSkeleton heightClass="h-64" />
          </div>
          <TableSkeleton rows={5} showAvatar={false} />
        </div>
      ) : (
        <>

      <AIReceptionistStats stats={stats} />

      <div className="grid gap-5 xl:grid-cols-[minmax(0,1.8fr)_minmax(290px,1fr)]">
        <CallAnalytics outcomes={outcomes} volume={volume} />
        <div className="space-y-5">
          <AppointmentConversion
            bookings={stats.appointmentsBooked}
            conversionPercent={stats.conversionPercent}
            totalCalls={stats.totalCalls}
          />
          <ReceptionistStatus status={serviceStatus} />
          <div className="rounded-lg border border-[#E2E7E1] bg-card p-4">
            <p className="font-heading text-sm font-semibold text-[#162420]">
              Emergency Escalation Contacts
            </p>
            <p className="mt-1 text-xs text-[#5D6E68]">
              Manage the priority hospital numbers spoken when callers report emergencies or request a human.
            </p>
            <Link
              className="mt-3 inline-flex items-center gap-1.5 rounded-md bg-[#E6F2EE] px-3 py-1.5 text-xs font-medium text-[#2A7B67] transition-colors hover:bg-[#2A7B67] hover:text-white"
              href="/admin/knowledge-base#emergency-contacts"
            >
              Configure emergency contacts
              <ChevronRight aria-hidden="true" size={14} />
            </Link>
          </div>
        </div>
      </div>

      <section aria-label="Call history management" className="space-y-4">
        <div>
          <h2 className="text-lg font-semibold text-primary">Call history</h2>
          <p className="mt-1 text-sm text-muted">
            Search call records, review conversation transcripts and inspect outcomes.
          </p>
        </div>
        <CallFilters filters={filters} onChange={updateFilters} onReset={resetFilters} />
        <CallHistoryTable
          calls={pageCalls}
          currentPage={visiblePage}
          pageCount={pageCount}
          pageSize={pageSize}
          sortKey={sortKey}
          sortOrder={sortOrder}
          totalCalls={filteredCalls.length}
          onPageChange={setCurrentPage}
          onSort={changeSort}
          onView={setSelectedCall}
          onReset={resetFilters}
        />
      </section>

      {selectedCall && (
        <CallDetailsPanel call={selectedCall} onClose={() => setSelectedCall(null)} />
      )}
        </>
      )}
    </div>
  );
}

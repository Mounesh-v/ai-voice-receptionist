"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import {
  AIReceptionistAnalytics,
  type AIReportSummary,
} from "@/components/admin/reports/AIReceptionistAnalytics";
import { AppointmentAnalyticsChart } from "@/components/admin/reports/AppointmentAnalyticsChart";
import { DepartmentAnalyticsChart } from "@/components/admin/reports/DepartmentAnalyticsChart";
import { DoctorPerformanceTable } from "@/components/admin/reports/DoctorPerformanceTable";
import { KnowledgeGapAnalytics } from "@/components/admin/reports/KnowledgeGapAnalytics";
import { PatientAnalytics } from "@/components/admin/reports/PatientAnalytics";
import { ReportExportDialog } from "@/components/admin/reports/ReportExportDialog";
import { ReportHeader } from "@/components/admin/reports/ReportHeader";
import {
  ReportStats,
  type ReportStatsSummary,
} from "@/components/admin/reports/ReportStats";
import type {
  AITrendPoint,
  AppointmentTrendPoint,
  DepartmentMetric,
  DistributionPoint,
  DoctorPerformance,
  PatientTrendPoint,
  ReportDateRange,
} from "@/types/reports";

type BackendReportsResponse = {
  range: ReportDateRange;
  stats: ReportStatsSummary;
  appointments: AppointmentTrendPoint[];
  departments: DepartmentMetric[];
  patientTrends: PatientTrendPoint[];
  genderDistribution: DistributionPoint[];
  ageDistribution: DistributionPoint[];
  doctorPerformance: DoctorPerformance[];
  aiAnalytics: {
    summary: AIReportSummary;
    aiCalls: AITrendPoint[];
    aiOutcomes: DistributionPoint[];
  };
};

const emptyReportData: BackendReportsResponse = {
  range: "30d",
  stats: {
    totalAppointments: 0,
    totalPatients: 0,
    totalDoctors: 0,
    aiCallsHandled: 0,
  },
  appointments: [],
  departments: [],
  patientTrends: [],
  genderDistribution: [],
  ageDistribution: [],
  doctorPerformance: [],
  aiAnalytics: {
    summary: {
      callsHandled: 0,
      successfulCalls: 0,
      missedCalls: 0,
      appointmentsBooked: 0,
      conversionPercent: 0,
      avgDurationSeconds: 0,
    },
    aiCalls: [],
    aiOutcomes: [],
  },
};

export function ReportsManagement() {
  const [dateRange, setDateRange] = useState<ReportDateRange>("30d");
  const [data, setData] = useState<BackendReportsResponse>(emptyReportData);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [exportOpen, setExportOpen] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api
      .get<BackendReportsResponse>(`/api/admin/reports?range=${dateRange}`)
      .then((res) => {
        if (cancelled) return;
        setData(res);
        setLoadError("");
        setLoading(false);
      })
      .catch((err) => {
        if (cancelled) return;
        setLoadError(
          err instanceof Error ? err.message : "Could not load reports.",
        );
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [dateRange]);

  return (
    <div className="space-y-6">
      <ReportHeader
        dateRange={dateRange}
        onDateRangeChange={(nextRange) => {
          setLoading(true);
          setLoadError("");
          setDateRange(nextRange);
        }}
        onExport={() => setExportOpen(true)}
      />

      {loadError && (
        <p
          className="rounded-md border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
          role="alert"
        >
          {loadError}
        </p>
      )}
      {loading && (
        <p className="rounded-lg border border-border bg-card px-4 py-6 text-center text-sm text-muted">
          Loading reports...
        </p>
      )}

      <ReportStats stats={data.stats} />
      <AppointmentAnalyticsChart
        data={data.appointments}
        dateRange={dateRange}
      />
      <div className="grid gap-6 xl:grid-cols-2">
        <PatientAnalytics
          ageDistribution={data.ageDistribution}
          dateRange={dateRange}
          genderDistribution={data.genderDistribution}
          patientTrends={data.patientTrends}
        />
        <DepartmentAnalyticsChart
          dateRange={dateRange}
          departments={data.departments}
        />
      </div>
      <DoctorPerformanceTable doctorPerformance={data.doctorPerformance} />
      <AIReceptionistAnalytics
        aiCalls={data.aiAnalytics.aiCalls}
        aiOutcomes={data.aiAnalytics.aiOutcomes}
        dateRange={dateRange}
        summary={data.aiAnalytics.summary}
      />
      <KnowledgeGapAnalytics />
      {exportOpen && (
        <ReportExportDialog
          initialData={{
            appointments: data.appointments,
            patientTrends: data.patientTrends,
            departments: data.departments,
            doctorPerformance: data.doctorPerformance,
            aiCalls: data.aiAnalytics.aiCalls,
          }}
          initialRange={dateRange}
          onClose={() => setExportOpen(false)}
        />
      )}
    </div>
  );
}

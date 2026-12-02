"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, useCallback } from "react";
import { useAuth } from "./components/AuthProvider";
import Sidebar from "./components/Sidebar";
import DashboardView from "./components/DashboardView";
import AiReceptionistView from "./components/AiReceptionistView";
import BookAppointmentView from "./components/BookAppointmentView";
import MyAppointmentsView from "./components/MyAppointmentsView";
import ProfileView from "./components/ProfileView";
import HospitalInfoView from "./components/HospitalInfoView";
import { Menu } from "lucide-react";
import { apiRequest } from "../lib/api";
import { DashboardSkeleton } from "../components/ui/Skeleton";
import { PageReveal } from "../components/ui/MotionPrimitives";
import { toast } from "sonner";

export default function Home() {
  const { user, loading, logout } = useAuth();
  const router = useRouter();

  const [activeTab, setActiveTab] = useState("dashboard");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [appointments, setAppointments] = useState([]);
  const [doctorsMap, setDoctorsMap] = useState({});
  const [dataLoading, setDataLoading] = useState(false);
  const [highlightedAppointmentId, setHighlightedAppointmentId] = useState(null);

  // Fetch user appointments and doctors catalog
  const loadPortalData = useCallback(async () => {
    if (!user) return;
    setDataLoading(true);
    try {
      const [aptRes, docRes] = await Promise.all([
        apiRequest("/api/appointments/my"),
        apiRequest("/api/doctors"),
      ]);

      if (aptRes.ok) {
        const aptData = await aptRes.json();
        setAppointments(aptData?.appointments || []);
      }

      if (docRes.ok) {
        const docData = await docRes.json();
        const docs = docData?.doctors || [];
        const map = {};
        docs.forEach((doc) => {
          map[doc.doctor_id] = doc;
        });
        setDoctorsMap(map);
      }
    } catch (err) {
      console.error("Failed to load patient appointments or doctors:", err);
    } finally {
      setDataLoading(false);
    }
  }, [user]);

  useEffect(() => {
    if (!loading && !user) {
      router.replace("/login");
    } else if (user) {
      loadPortalData();
    }
  }, [loading, user, router, loadPortalData]);

  // Re-fetch appointments/doctors when switching to Appointments or Dashboard,
  // or when the browser tab regains focus, so changes from AI Receptionist appear without a page refresh.
  useEffect(() => {
    if (!user) return;
    if (activeTab === "appointments" || activeTab === "dashboard") {
      loadPortalData();
    }
  }, [activeTab, user, loadPortalData]);

  useEffect(() => {
    if (!user) return;
    const handleFocus = () => {
      if (activeTab === "appointments" || activeTab === "dashboard") {
        loadPortalData();
      }
    };
    window.addEventListener("focus", handleFocus);
    return () => window.removeEventListener("focus", handleFocus);
  }, [activeTab, user, loadPortalData]);

  if (loading || !user) {
    return (
      <div className="min-h-screen bg-[#F7F8F5] p-5 sm:p-8">
        <div className="mx-auto max-w-[1440px]">
          <DashboardSkeleton />
        </div>
      </div>
    );
  }

  const handleLogout = async () => {
    await logout();
    toast.info("You have been logged out", { id: "auth-logout" });
    router.replace("/login");
  };

  const tabTitles = {
    dashboard: "Patient Dashboard",
    receptionist: "Voice Receptionist",
    book: "Book Appointment",
    appointments: "My Appointments",
    profile: "My Profile",
    hospital: "Hospital Info",
  };

  return (
    <div className="flex min-h-screen bg-background text-foreground font-sans antialiased">
      {/* Sidebar Navigation */}
      <Sidebar
        activeTab={activeTab}
        setActiveTab={setActiveTab}
        onLogout={handleLogout}
        user={user}
        isOpen={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
      />

      {/* Main Content Viewport */}
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        {/* Top Navbar */}
        <header className="sticky top-0 z-30 flex h-16 items-center justify-between border-b border-border bg-card px-5 sm:px-8">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open navigation menu"
              className="flex h-9 w-9 items-center justify-center rounded-lg border border-[#E2E7E1] text-[#5D6E68] transition-colors hover:bg-[#EEF1EC] hover:text-[#162420] lg:hidden focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2A7B67]"
            >
              <Menu className="h-[18px] w-[18px]" strokeWidth={1.5} aria-hidden="true" />
            </button>

            <div>
              <h1 className="font-heading text-base font-semibold text-[#162420]">
                {tabTitles[activeTab] || "Patient Portal"}
              </h1>
              <p className="hidden text-xs text-[#5D6E68] sm:block">
                City Care Hospital
              </p>
            </div>
          </div>

          {/* User Status Menu */}
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setActiveTab("profile")}
              className="flex cursor-pointer items-center gap-2.5 rounded-lg border border-[#E2E7E1] bg-[#F7F8F5] px-2.5 py-1.5 transition-colors hover:bg-[#EEF1EC] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2A7B67]"
            >
              <div className="flex h-7 w-7 items-center justify-center rounded-full bg-[#2A7B67] font-heading text-xs font-semibold text-white">
                {user?.name ? user.name[0].toUpperCase() : "P"}
              </div>
              <div className="hidden text-left md:block">
                <p className="max-w-32 truncate text-xs font-medium text-foreground">
                  {user?.name || "Patient"}
                </p>
                <p className="text-[11px] text-muted">Patient</p>
              </div>
            </button>
          </div>
        </header>

        {/* Dynamic Page Content */}
        <main className="mx-auto w-full max-w-[1440px] flex-1 overflow-y-auto p-5 sm:p-8">
          <PageReveal key={activeTab}>
            {activeTab === "dashboard" && (
            <DashboardView
              user={user}
              onNavigate={(tab) => setActiveTab(tab)}
              appointments={appointments}
              doctorsMap={doctorsMap}
              isLoading={dataLoading}
              highlightedAppointmentId={highlightedAppointmentId}
            />
          )}

          {activeTab === "receptionist" && (
            <AiReceptionistView
              user={user}
              onBookViaUi={() => setActiveTab("book")}
              onBookingConfirmed={(newId) => {
                if (newId) {
                  setHighlightedAppointmentId(newId);
                  window.setTimeout(() => setHighlightedAppointmentId(null), 2500);
                }
                loadPortalData();
              }}
            />
          )}

          {activeTab === "book" && (
            <BookAppointmentView
              user={user}
              onBookingSuccess={(newId) => {
                if (newId) {
                  setHighlightedAppointmentId(newId);
                  window.setTimeout(() => setHighlightedAppointmentId(null), 2500);
                }
                loadPortalData();
                setActiveTab("appointments");
              }}
            />
          )}

          {activeTab === "appointments" && (
            <MyAppointmentsView
              appointments={appointments}
              doctorsMap={doctorsMap}
              onRefresh={loadPortalData}
              onNavigateToBook={() => setActiveTab("book")}
              isLoading={dataLoading}
              highlightedAppointmentId={highlightedAppointmentId}
            />
          )}

          {activeTab === "profile" && <ProfileView user={user} />}

            {activeTab === "hospital" && (
              <HospitalInfoView onNavigateToBook={() => setActiveTab("book")} />
            )}
          </PageReveal>
        </main>
      </div>
    </div>
  );
}

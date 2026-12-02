"use client";

import {
  LayoutDashboard,
  Mic,
  CalendarCheck,
  User,
  Building2,
  LogOut,
  Stethoscope,
} from "lucide-react";

export default function Sidebar({
  activeTab,
  setActiveTab,
  onLogout,
  user,
  isOpen,
  onClose,
}) {
  const navItems = [
    { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
    { id: "receptionist", label: "Voice Receptionist", icon: Mic },
    { id: "appointments", label: "My Appointments", icon: CalendarCheck },
    { id: "profile", label: "My Profile", icon: User },
    { id: "hospital", label: "Hospital Info", icon: Building2 },
  ];

  return (
    <>
      {/* Mobile Backdrop */}
      {isOpen && (
        <div
          onClick={onClose}
          className="fixed inset-0 z-40 bg-primary/40 lg:hidden"
        />
      )}

      {/* Sidebar Container */}
      <aside
        aria-label="Patient navigation"
        className={`fixed inset-y-0 left-0 z-50 flex w-64 flex-col bg-surface-sidebar text-slate-300 transition-transform duration-200 ease-out lg:static lg:translate-x-0 ${
          isOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        {/* Brand / Logo */}
        <div className="flex h-16 items-center gap-3 border-b border-white/10 px-5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent text-white">
            <Stethoscope className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
          </div>
          <div className="min-w-0">
            <p className="text-base font-semibold leading-none text-white">
              MediVoice
            </p>
            <p className="mt-1 text-xs text-slate-400">City Care Hospital</p>
          </div>
        </div>

        {/* Navigation Items */}
        <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-5">
          {navItems.map((item) => {
            const Icon = item.icon;
            const isActive = activeTab === item.id;

            return (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  setActiveTab(item.id);
                  if (onClose) onClose();
                }}
                aria-current={isActive ? "page" : undefined}
                className={`flex h-9 w-full items-center gap-3 rounded-lg px-3 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                  isActive
                    ? "bg-white/12 text-white"
                    : "text-slate-300 hover:bg-white/6 hover:text-white"
                }`}
              >
                <span className="flex w-5 shrink-0 items-center justify-center">
                  <Icon
                    className={`h-[18px] w-[18px] ${
                      isActive ? "text-teal-300" : "text-slate-400"
                    }`}
                    strokeWidth={1.5}
                    aria-hidden="true"
                  />
                </span>
                <span className="truncate">{item.label}</span>
              </button>
            );
          })}
        </nav>

        {/* User Info & Logout */}
        <div className="border-t border-white/10 p-4">
          <div className="mb-3 flex items-center gap-3 px-2 py-1.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-white/10 text-xs font-medium text-white">
              {user?.name ? user.name[0].toUpperCase() : "P"}
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-medium text-white">
                {user?.name || "Patient"}
              </p>
              <p className="truncate text-[11px] text-slate-400">
                {user?.email || "patient@hospital.com"}
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onLogout}
            className="flex h-9 w-full items-center gap-3 rounded-lg px-3 text-sm font-medium text-slate-300 transition-colors hover:bg-white/6 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            <span className="flex w-5 shrink-0 items-center justify-center">
              <LogOut className="h-[18px] w-[18px] text-slate-400" strokeWidth={1.5} aria-hidden="true" />
            </span>
            <span>Log out</span>
          </button>
        </div>
      </aside>
    </>
  );
}

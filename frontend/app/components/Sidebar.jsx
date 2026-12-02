"use client";

import {
  LayoutDashboard,
  Mic,
  CalendarCheck,
  User,
  Hospital,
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
    { id: "receptionist", label: "AI Receptionist", icon: Mic, highlight: true },
    { id: "appointments", label: "My Appointments", icon: CalendarCheck },
    { id: "profile", label: "My Profile", icon: User },
    { id: "hospital", label: "Hospital Information", icon: Hospital },
  ];

  return (
    <>
      {/* Mobile Backdrop */}
      {isOpen && (
        <div
          onClick={onClose}
          className="fixed inset-0 z-40 bg-[#162420]/40 backdrop-blur-xs lg:hidden"
        />
      )}

      {/* Sidebar Container */}
      <aside
        className={`fixed inset-y-0 left-0 z-50 flex w-64 flex-col bg-[#1C352D] text-[#D7E2DD] transition-transform duration-200 lg:static lg:translate-x-0 ${
          isOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        {/* Brand / Logo */}
        <div className="flex h-16 items-center gap-3 border-b border-white/10 px-5">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-[#2A7B67] text-white">
            <Stethoscope className="h-4 w-4" strokeWidth={1.75} />
          </div>
          <div className="min-w-0">
            <h1 className="font-heading text-base font-semibold text-white truncate">
              MediVoice
            </h1>
            <p className="text-[11px] text-[#A8BEB5] truncate">City Care Hospital</p>
          </div>
        </div>

        {/* Navigation Items */}
        <nav aria-label="Patient portal navigation" className="flex-1 space-y-1 overflow-y-auto px-3 py-5">
          {navItems.map((item) => {
            const Icon = item.icon;
            const isActive = activeTab === item.id;

            return (
              <button
                key={item.id}
                onClick={() => {
                  setActiveTab(item.id);
                  if (onClose) onClose();
                }}
                aria-current={isActive ? "page" : undefined}
                className={`flex w-full items-center gap-3 rounded-lg border-l-2 px-3 py-2.5 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2A7B67] ${
                  isActive
                    ? "border-[#2A7B67] bg-[#27483E] text-white"
                    : "border-transparent text-[#C7D6D0] hover:bg-[#27483E]/60 hover:text-white"
                }`}
              >
                <Icon
                  className={`h-4 w-4 shrink-0 ${
                    isActive ? "text-[#7ED4BE]" : "text-[#9AB3AA]"
                  }`}
                  strokeWidth={1.75}
                />
                <span className="truncate">{item.label}</span>
                {item.highlight && !isActive && (
                  <span className="ml-auto h-1.5 w-1.5 rounded-full bg-[#D97736]" />
                )}
              </button>
            );
          })}
        </nav>

        {/* User Info & Logout Button */}
        <div className="border-t border-white/10 p-3">
          <div className="mb-2 flex items-center gap-3 rounded-lg px-2.5 py-2">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#27483E] text-xs font-semibold text-white">
              {user?.name ? user.name[0].toUpperCase() : "U"}
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-medium text-white">
                {user?.name || "Patient"}
              </p>
              <p className="truncate text-[11px] text-[#9AB3AA]">
                {user?.email || "patient@hospital.com"}
              </p>
            </div>
          </div>

          <button
            onClick={onLogout}
            className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium text-[#E9A398] transition-colors hover:bg-white/8 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2A7B67]"
          >
            <LogOut className="h-4 w-4 shrink-0" strokeWidth={1.75} />
            <span>Logout</span>
          </button>
        </div>
      </aside>
    </>
  );
}

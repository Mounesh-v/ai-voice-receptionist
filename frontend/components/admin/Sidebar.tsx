"use client";

import Link from "next/link";
import { useRef } from "react";
import { toast } from "sonner";
import { gsap, useGSAP } from "@/lib/gsap";
import {
  BarChart3,
  BookOpen,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  Headset,
  LayoutDashboard,
  LogOut,
  Settings,
  Stethoscope,
  UsersRound,
  X,
} from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import {
  isPathActive,
  navigationItems,
  type NavigationKey,
} from "@/lib/navigation";
import { useAuth } from "@/app/components/AuthProvider";

const icons = {
  dashboard: LayoutDashboard,
  appointments: CalendarDays,
  doctors: Stethoscope,
  patients: UsersRound,
  receptionist: Headset,
  knowledge: BookOpen,
  reports: BarChart3,
  settings: Settings,
  logout: LogOut,
} satisfies Record<NavigationKey, typeof LayoutDashboard>;

type SidebarProps = {
  isCollapsed: boolean;
  isMobile: boolean;
  onNavigate: () => void;
  onToggleCollapse: () => void;
  onClose?: () => void;
};

export function Sidebar({
  isCollapsed,
  isMobile,
  onNavigate,
  onToggleCollapse,
  onClose,
}: SidebarProps) {
  const pathname = usePathname();
  const router = useRouter();
  const { logout } = useAuth();
  const showLabels = isMobile || !isCollapsed;
  const mainItems = navigationItems.filter((item) => item.key !== "logout");
  const logoutItem = navigationItems.find((item) => item.key === "logout");
  const asideRef = useRef<HTMLElement>(null);

  useGSAP(
    () => {
      if (isMobile || !asideRef.current) return;
      const targetWidth = isCollapsed ? 76 : 256;
      const labels = asideRef.current.querySelectorAll("[data-sidebar-label]");

      const mm = gsap.matchMedia();
      mm.add("(prefers-reduced-motion: no-preference)", () => {
        gsap.to(asideRef.current, {
          width: targetWidth,
          duration: 0.28,
          ease: "power2.inOut",
          overwrite: "auto",
        });
        if (!isCollapsed && labels.length) {
          gsap.fromTo(
            labels,
            { opacity: 0 },
            { opacity: 1, duration: 0.22, delay: 0.08, ease: "power2.out" },
          );
        }
      });

      return () => mm.revert();
    },
    { scope: asideRef, dependencies: [isCollapsed, isMobile] },
  );

  const handleLogout = async () => {
    await logout();
    toast.info("You have been logged out", { id: "auth-logout" });
    router.replace("/login");
  };

  const renderItem = (item: (typeof navigationItems)[number]) => {
    const Icon = icons[item.key];
    const active = isPathActive(pathname, item.href);
    const isLogout = item.key === "logout";

    if (isLogout) {
      return (
        <button
          key={item.key}
          className={`flex min-h-11 w-full items-center gap-3 rounded-md border-l-2 px-3 text-sm transition-colors border-transparent text-white/75 hover:bg-white/10 hover:text-white ${
            showLabels ? "" : "justify-center px-0"
          }`}
          onClick={() => {
            onNavigate();
            void handleLogout();
          }}
          title={showLabels ? undefined : item.label}
          type="button"
        >
          <Icon aria-hidden="true" className="shrink-0" size={18} strokeWidth={1.5} />
          <span data-sidebar-label className={showLabels ? "truncate" : "sr-only"}>{item.label}</span>
        </button>
      );
    }

    return (
      <Link
        key={item.key}
        aria-current={active ? "page" : undefined}
        className={`flex min-h-11 items-center gap-3 rounded-lg border-l-2 px-3 text-sm transition-colors ${
          active
            ? "border-[#2A7B67] bg-[#27483E] font-medium text-white"
            : "border-transparent text-white/75 hover:bg-white/10 hover:text-white"
        } ${showLabels ? "" : "justify-center px-0"}`}
        href={item.href}
        onClick={onNavigate}
        title={showLabels ? undefined : item.label}
      >
        <Icon aria-hidden="true" className="shrink-0" size={18} strokeWidth={1.5} />
        <span data-sidebar-label className={showLabels ? "truncate" : "sr-only"}>{item.label}</span>
      </Link>
    );
  };

  return (
    <aside
      ref={asideRef}
      aria-label="Hospital administration"
      className={`flex h-full flex-col bg-[#1C352D] text-white ${
        isMobile ? "w-full" : isCollapsed ? "w-[76px]" : "w-64"
      }`}
    >
      <div
        className={`flex h-16 shrink-0 items-center border-b border-white/10 ${
          showLabels ? "gap-3 px-5" : "justify-center px-2"
        }`}
      >
        <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-[#2A7B67] text-white">
          <Stethoscope aria-hidden="true" size={18} strokeWidth={1.5} />
        </span>
        {showLabels && (
          <span className="min-w-0 flex-1">
            <span className="block truncate font-heading text-sm font-semibold text-white">
              AI Hospital
            </span>
            <span className="mt-0.5 block text-xs text-[#A8BEB5]">
              Practice Management
            </span>
          </span>
        )}
        {isMobile && onClose && (
          <button
            aria-label="Close navigation menu"
            className="ml-auto rounded-md p-2 text-white/75 transition-colors hover:bg-white/10 hover:text-white"
            onClick={onClose}
            type="button"
          >
            <X aria-hidden="true" size={18} strokeWidth={1.5} />
          </button>
        )}
      </div>

      <nav aria-label="Main navigation" className="flex-1 overflow-y-auto p-3">
        <ul className="space-y-1">{mainItems.map(renderItem)}</ul>
        <div className="my-4 border-t border-white/10" />
        {logoutItem && renderItem(logoutItem)}
      </nav>

      {!isMobile && (
        <div className="border-t border-white/10 p-3">
          <button
            aria-label={isCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-expanded={!isCollapsed}
            className={`flex min-h-10 w-full items-center gap-3 rounded-md px-3 text-sm text-white/75 transition-colors hover:bg-white/10 hover:text-white ${
              isCollapsed ? "justify-center px-0" : ""
            }`}
            onClick={onToggleCollapse}
            type="button"
          >
            {isCollapsed ? (
              <ChevronRight aria-hidden="true" size={18} strokeWidth={1.5} />
            ) : (
              <>
                <ChevronLeft aria-hidden="true" size={18} strokeWidth={1.5} />
                <span>Collapse sidebar</span>
              </>
            )}
          </button>
        </div>
      )}
    </aside>
  );
}

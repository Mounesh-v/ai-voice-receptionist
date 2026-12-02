"use client";

import { useState } from "react";
import { LogOut, Menu, Search } from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import { getPageTitle } from "@/lib/navigation";
import { useAuth } from "@/app/components/AuthProvider";
import { toast } from "sonner";

type HeaderProps = {
  onOpenMenu: () => void;
};

export function Header({ onOpenMenu }: HeaderProps) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, logout } = useAuth();
  const pageTitle = getPageTitle(pathname);
  const [searchText, setSearchText] = useState("");
  const [showSearchNotice, setShowSearchNotice] = useState(false);

  const displayName = user?.name || "Admin";
  const initials =
    displayName
      .split(/\s+/)
      .filter(Boolean)
      .map((part) => part[0]?.toUpperCase() ?? "")
      .slice(0, 2)
      .join("") || "A";

  const handleLogout = async () => {
    await logout();
    toast.info("You have been logged out", { id: "auth-logout" });
    router.replace("/login");
  };

  return (
    <header className="z-10 border-b border-border bg-card px-5 md:px-8">
      <div className="mx-auto flex min-h-20 max-w-6xl flex-wrap items-center gap-x-6 gap-y-3 py-3">
        <div className="flex min-w-0 flex-1 items-center gap-3">
          <button
            aria-label="Open navigation menu"
            className="rounded-md p-2 text-muted transition-colors hover:bg-[#EEF1EC] hover:text-primary md:hidden"
            onClick={onOpenMenu}
            type="button"
          >
            <Menu aria-hidden="true" size={20} strokeWidth={1.5} />
          </button>
          <div className="min-w-0">
            <p className="mb-1 truncate text-xs text-muted">
              Home <span className="px-1 text-border">/</span> {pageTitle}
            </p>
            <h1 className="truncate text-lg font-semibold leading-6 text-primary">
              {pageTitle}
            </h1>
          </div>
        </div>

        <label className="relative order-3 flex h-10 w-full items-center gap-2 rounded-md border border-border bg-background px-3 text-muted focus-within:border-accent focus-within:ring-2 focus-within:ring-accent/15 md:order-none md:w-64">
          <Search aria-hidden="true" className="shrink-0" size={16} strokeWidth={1.5} />
          <span className="sr-only">Workspace search, demo only</span>
          <input
            className="min-w-0 flex-1 bg-transparent text-sm text-primary outline-none placeholder:text-muted/70"
            aria-label="Workspace search (demo only)"
            onChange={(event) => {
              setSearchText(event.target.value);
              setShowSearchNotice(false);
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter" && searchText.trim()) {
                setShowSearchNotice(true);
              }
            }}
            placeholder="Search (demo only)"
            type="search"
            value={searchText}
          />
          {showSearchNotice && (
            <span
              className="absolute left-0 top-full z-30 mt-2 w-72 rounded-md border border-border bg-card px-3 py-2 text-xs leading-5 text-muted shadow-sm"
              role="status"
            >
              Workspace search is a demo control and is not connected to page data.
            </span>
          )}
        </label>

        <div className="ml-auto flex items-center gap-3 md:ml-0 md:gap-5">
          <div className="flex items-center gap-2.5 md:gap-3">
            <div
              aria-label={`Admin profile: ${displayName}`}
              className="flex size-9 shrink-0 items-center justify-center rounded-full bg-[#2A7B67] font-heading text-xs font-semibold text-white"
            >
              {initials}
            </div>
            <div className="hidden min-w-0 sm:block">
              <p className="truncate text-sm font-medium leading-5 text-primary">
                {displayName}
              </p>
              <p className="truncate text-xs leading-4 text-muted">
                {user?.role === "admin" ? "Administrator" : "User"}
              </p>
            </div>
            <button
              aria-label="Log out"
              className="rounded-md p-2 text-muted transition-colors hover:bg-[#EEF1EC] hover:text-primary"
              onClick={() => void handleLogout()}
              title="Log out"
              type="button"
            >
              <LogOut aria-hidden="true" size={18} strokeWidth={1.5} />
            </button>
          </div>
        </div>
      </div>
    </header>
  );
}

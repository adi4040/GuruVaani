"use client";

import { cn } from "@guruvaani/ui/lib/utils";
import {
  AlertCircle,
  BadgeCheck,
  BookOpen,
  FileUp,
  Library,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import {
  useWorkspaceState,
  WorkspaceStateProvider,
} from "@/components/workspace-state-provider";
import { API_BASE_URL } from "@/lib/api/client";

const NAV_ITEMS = [
  {
    href: "/",
    label: "Ask GuruVaani",
    icon: Sparkles,
  },
  {
    href: "/library",
    label: "Discourse Library",
    icon: Library,
  },
  {
    href: "/upload",
    label: "Upload Discourse",
    icon: FileUp,
  },
] as const;

function AppShellInner({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { archiveStatus, refreshArchiveStatus } = useWorkspaceState();

  return (
    <div className="flex min-h-screen flex-col bg-surface text-on-surface">
      <header className="sticky top-0 z-30 border-b border-outline-variant bg-surface-container-low">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
          {/* Brand identity */}
          <Link href="/" className="flex items-center gap-4">
            <span className="flex size-9 items-center justify-center rounded-full bg-primary text-primary-foreground">
              <BookOpen className="size-5" aria-hidden="true" />
            </span>
            <span className="flex items-baseline gap-2">
              <span className="font-serif text-[24px] leading-[32px] font-semibold text-on-surface">
                GuruVaani
              </span>
              <span className="text-[13px] leading-[20px] text-on-surface-variant">
                गुरुवाणी
              </span>
            </span>
          </Link>

          {/* Center pill navigation */}
          <nav
            aria-label="Primary navigation"
            className="order-3 flex w-full items-center gap-1 overflow-x-auto rounded-full border border-outline-variant bg-surface-container p-1 sm:order-none sm:w-auto"
          >
            {NAV_ITEMS.map((item) => {
              const isActive =
                item.href === "/"
                  ? pathname === "/"
                  : pathname.startsWith(item.href);
              const Icon = item.icon;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={cn(
                    "inline-flex shrink-0 items-center gap-1.5 rounded-full px-4 py-1.5 text-[14px] leading-[20px] font-bold tracking-[0.1px] transition-colors duration-120 ease-out",
                    isActive
                      ? "bg-primary text-primary-foreground"
                      : "text-on-surface-variant hover:text-on-surface",
                  )}
                >
                  <Icon className="size-[18px]" aria-hidden="true" />
                  <span>{item.label}</span>
                </Link>
              );
            })}
          </nav>

          {/* Right live archive status pill */}
          {archiveStatus.state === "ready" && (
            <div
              className="inline-flex items-center gap-1.5 rounded-full bg-state-success-container px-4 py-1 text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-state-success-container tabular-nums"
              title={`Connected to ${API_BASE_URL}`}
            >
              <BadgeCheck className="size-4" aria-hidden="true" />
              <span>
                {archiveStatus.indexedCount}{" "}
                {archiveStatus.indexedCount === 1 ? "Discourse" : "Discourses"}{" "}
                Indexed
              </span>
            </div>
          )}

          {archiveStatus.state === "loading" && (
            <div
              className="inline-flex items-center gap-1.5 rounded-full bg-state-pending-container px-4 py-1 text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-state-pending-container"
              title={`Connecting to ${API_BASE_URL}`}
            >
              <RefreshCw className="size-3.5 animate-spin" aria-hidden="true" />
              <span>Syncing Archive</span>
            </div>
          )}

          {archiveStatus.state === "offline" && (
            <button
              type="button"
              onClick={() => void refreshArchiveStatus()}
              title={`API unreachable at ${API_BASE_URL}. Click to retry.`}
              className="inline-flex items-center gap-1.5 rounded-full bg-state-failed-container px-4 py-1 text-[12px] leading-[16px] font-bold tracking-[0.25px] text-on-state-failed-container transition-colors duration-120 ease-out hover:opacity-90"
            >
              <AlertCircle className="size-4" aria-hidden="true" />
              <span>API Unreachable</span>
            </button>
          )}
        </div>
      </header>

      <main className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-6 px-4 pt-5 pb-10 sm:px-6 sm:pt-6 sm:pb-12">
        {children}
      </main>
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <WorkspaceStateProvider>
      <AppShellInner>{children}</AppShellInner>
    </WorkspaceStateProvider>
  );
}

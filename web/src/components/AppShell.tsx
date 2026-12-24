"use client";

import React, { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { Activity, CheckCircle2, ChevronRight, Database, Home, Menu, Moon, Sun, X } from "lucide-react";
import { SIDEBAR_NAV_ITEMS, SidebarNav } from "@/components/SidebarNav";
import { COMPLIANCE_BANNER_TEXT } from "@/lib/format";

function BreadcrumbBar() {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const activeItem =
    SIDEBAR_NAV_ITEMS.find((i) => (i.href === "/" ? pathname === "/" : pathname.startsWith(i.href))) ??
    SIDEBAR_NAV_ITEMS[0];

  const drg = searchParams.get("drg");
  const hospital = searchParams.get("hospital");
  const preset = searchParams.get("preset");

  return (
    <nav
      aria-label="Breadcrumb"
      className="mb-4 flex flex-wrap items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300"
    >
      <Link
        href="/"
        className="inline-flex items-center gap-1 font-medium text-slate-600 hover:text-blue-700 dark:text-slate-300 dark:hover:text-blue-400"
      >
        <Home className="h-3.5 w-3.5" aria-hidden="true" />
        <span>MediRate AI</span>
      </Link>
      <ChevronRight className="h-3.5 w-3.5 text-slate-500 dark:text-slate-400" aria-hidden="true" />
      <span className="font-semibold text-slate-900 dark:text-white">{activeItem.title}</span>
      {hospital && (
        <>
          <ChevronRight className="h-3.5 w-3.5 text-slate-500" aria-hidden="true" />
          <span className="rounded-md border border-blue-200 bg-blue-50 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-blue-800 dark:border-blue-500/30 dark:bg-blue-500/15 dark:text-blue-200">
            {hospital}
          </span>
        </>
      )}
      {drg && (
        <>
          <ChevronRight className="h-3.5 w-3.5 text-slate-500" aria-hidden="true" />
          <span className="rounded-md border border-blue-200 bg-blue-50 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-blue-800 dark:border-blue-500/30 dark:bg-blue-500/15 dark:text-blue-200">
            DRG {drg}
          </span>
        </>
      )}
      {preset && (
        <>
          <ChevronRight className="h-3.5 w-3.5 text-slate-500" aria-hidden="true" />
          <span className="rounded-md border border-slate-200 bg-white px-1.5 py-0.5 text-[11px] font-medium text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300">
            Preset: {preset.replace(/_/g, " ")}
          </span>
        </>
      )}
    </nav>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [dbStatus, setDbStatus] = useState<"checking" | "postgres" | "snapshot" | "degraded">("checking");
  const [anomalyCount, setAnomalyCount] = useState<number | null>(null);
  const [isDark, setIsDark] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  useEffect(() => {
    setIsDark(document.documentElement.classList.contains("dark"));
  }, []);

  useEffect(() => {
    setMobileMenuOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!mobileMenuOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMobileMenuOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mobileMenuOpen]);

  useEffect(() => {
    let cancelled = false;
    fetch("/api/health")
      .then(async (res) => {
        if (!res.ok) throw new Error("Health check degraded");
        return res.json();
      })
      .then((data) => {
        if (!cancelled) {
          if (data.status === "ok" && data.database === "connected") {
            setDbStatus("postgres");
          } else if (data.status === "ok" && data.database === "snapshot_fallback") {
            setDbStatus("snapshot");
          } else {
            setDbStatus("degraded");
          }
          setAnomalyCount(data.counts?.anomalies ?? null);
        }
      })
      .catch(() => {
        if (!cancelled) setDbStatus("degraded");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const toggleTheme = () => {
    const next = !isDark;
    setIsDark(next);
    document.documentElement.classList.toggle("dark", next);
    try {
      localStorage.setItem("medirate_theme", next ? "dark" : "light");
    } catch {
      // ignore
    }
  };

  const statusPill = (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium tabular-nums whitespace-nowrap ${
        dbStatus === "postgres"
          ? "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-300"
          : dbStatus === "snapshot"
          ? "border-blue-200 bg-blue-50 text-blue-700 dark:border-blue-500/30 dark:bg-blue-500/10 dark:text-blue-300"
          : dbStatus === "checking"
          ? "border-slate-200 bg-slate-100 text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-400"
          : "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-300"
      }`}
    >
      {dbStatus === "postgres" || dbStatus === "snapshot" ? (
        <CheckCircle2 className="h-3.5 w-3.5" />
      ) : (
        <Database className="h-3.5 w-3.5" />
      )}
      {dbStatus === "postgres"
        ? `Postgres Live${anomalyCount !== null ? ` · ${anomalyCount}` : ""}`
        : dbStatus === "snapshot"
        ? `CA/TX Snapshot${anomalyCount !== null ? ` · ${anomalyCount}` : ""}`
        : dbStatus === "checking"
        ? "Checking DB..."
        : "DB Offline"}
    </span>
  );

  return (
    <div className="min-h-screen flex flex-col bg-slate-50 text-slate-900 dark:bg-[#070B14] dark:text-slate-100 transition-colors">
      {/* Persistent Top Compliance Strip */}
      <div className="border-b border-amber-200/80 bg-amber-50 px-4 py-1.5 text-center text-xs font-medium text-amber-900 dark:border-amber-500/20 dark:bg-amber-500/10 dark:text-amber-200">
        {COMPLIANCE_BANNER_TEXT}
      </div>

      {/* Slim Top Utility Header */}
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur dark:border-slate-800 dark:bg-[#0B1120]/95">
        <div className="flex items-center justify-between gap-3 px-4 py-2.5 sm:px-6">
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 lg:hidden dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
              aria-label="Open navigation menu"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-blue-600 text-white shadow-xs">
              <Activity className="h-4 w-4" />
            </div>
            <div>
              <div className="flex items-center gap-1.5">
                <span className="text-sm font-bold tracking-tight text-slate-900 whitespace-nowrap dark:text-white">
                  MediRate AI
                </span>
                <span className="rounded border border-blue-200 bg-blue-50 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-blue-700 whitespace-nowrap dark:border-blue-500/30 dark:bg-blue-500/15 dark:text-blue-300">
                  MS-DRG Audit
                </span>
              </div>
              <p className="hidden sm:block text-[11px] text-slate-600 whitespace-nowrap dark:text-slate-300">
                Public MRF Payment Transparency Workbench
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            <div className="hidden sm:block">{statusPill}</div>
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={isDark ? "Switch to light audit theme" : "Switch to dark theme"}
              title={isDark ? "Light Audit Theme" : "Dark Theme"}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-700 transition hover:bg-slate-100 hover:text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              {isDark ? <Sun className="h-4 w-4" aria-hidden="true" /> : <Moon className="h-4 w-4" aria-hidden="true" />}
            </button>
          </div>
        </div>
      </header>

      {/* Main Workspace: Persistent Left Sidebar (lg+) + Main Content */}
      <div className="mx-auto flex w-full max-w-[1440px] flex-1">
        <aside className="hidden lg:flex lg:w-64 lg:shrink-0 lg:flex-col lg:justify-between border-r border-slate-200 bg-white px-3 py-5 dark:border-slate-800 dark:bg-[#0B1120]">
          <div className="space-y-4">
            <p className="px-3 text-[10px] font-semibold uppercase tracking-wider text-slate-600 dark:text-slate-400">
              Audit Workflows
            </p>
            <SidebarNav anomalyCount={anomalyCount} />
          </div>

          <div className="mt-6 rounded-xl border border-slate-200 bg-slate-50 p-3 text-[11px] text-slate-700 dark:border-slate-800 dark:bg-slate-900/60 dark:text-slate-300">
            <p className="font-semibold text-slate-900 dark:text-slate-100">Privacy Guarantee</p>
            <p className="mt-1 leading-relaxed">
              Only anonymized IDs (<code className="font-mono">HOSP_001</code>) and peer tiers are shown. Real hospital
              names &amp; CCNs stay excluded.
            </p>
          </div>
        </aside>

        {/* Collapsible Mobile / Tablet Navigation Drawer */}
        {mobileMenuOpen && (
          <div className="fixed inset-0 z-50 flex lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation menu">
            <div
              className="animate-backdrop-in fixed inset-0 bg-slate-900/45 backdrop-blur-xs"
              onClick={() => setMobileMenuOpen(false)}
            />
            <aside className="relative z-10 flex h-full w-72 flex-col border-r border-slate-200 bg-white p-4 shadow-xl dark:border-slate-800 dark:bg-[#0B1120]">
              <div className="flex items-center justify-between border-b border-slate-200 pb-3 dark:border-slate-800">
                <div className="flex items-center gap-2">
                  <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-blue-600 text-white">
                    <Activity className="h-4 w-4" aria-hidden="true" />
                  </div>
                  <span className="text-sm font-bold text-slate-900 dark:text-white">MediRate AI</span>
                </div>
                <button
                  type="button"
                  onClick={() => setMobileMenuOpen(false)}
                  className="rounded-lg border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300"
                  aria-label="Close navigation menu"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>

              <div className="mt-4 flex-1 overflow-y-auto">
                <SidebarNav anomalyCount={anomalyCount} onNavigate={() => setMobileMenuOpen(false)} />
              </div>

              <div className="border-t border-slate-200 pt-3 space-y-2 dark:border-slate-800">
                <div>{statusPill}</div>
                <p className="text-[11px] text-slate-600 dark:text-slate-300">
                  Zero PII &bull; Anonymized peer views only.
                </p>
              </div>
            </aside>
          </div>
        )}

        <main className="min-w-0 flex-1 px-4 py-6 sm:px-6 lg:px-8">
          <Suspense fallback={null}>
            <BreadcrumbBar />
          </Suspense>
          {children}
        </main>
      </div>

      {/* Persistent Footer Compliance Banner */}
      <footer className="border-t border-slate-200 bg-white px-4 py-4 text-xs text-slate-700 sm:px-6 dark:border-slate-800 dark:bg-[#0B1120] dark:text-slate-300">
        <div className="mx-auto flex max-w-[1440px] flex-col items-start justify-between gap-2 sm:flex-row sm:items-center">
          <p className="text-slate-700 dark:text-slate-300">{COMPLIANCE_BANNER_TEXT}</p>
          <span className="shrink-0 text-[11px] text-slate-600 dark:text-slate-400">
            Anonymized Peer Views Only &bull; Zero Real Hospital Names or CCNs
          </span>
        </div>
      </footer>
    </div>
  );
}

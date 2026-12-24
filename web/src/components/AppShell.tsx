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
    <div className="min-h-screen flex bg-transparent text-slate-900 dark:text-slate-100 transition-colors">
      {/* Persistent Deep-Navy Clinical Sidebar (lg+) */}
      <aside className="hidden lg:flex lg:w-64 lg:shrink-0 lg:flex-col lg:justify-between bg-gradient-to-b from-[#0B1F3A] via-[#0D2545] to-[#091A30] text-slate-100 shadow-xl shadow-slate-900/15">
        <div className="flex flex-col flex-1 px-3.5 py-5">
          <Link href="/" className="flex items-center gap-3 px-2 pb-5 border-b border-white/10 group">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-teal-400 to-cyan-500 text-white shadow-lg shadow-teal-500/25 transition group-hover:scale-105">
              <Activity className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <span className="block text-base font-bold tracking-tight text-white">MediRate AI</span>
              <span className="block text-[11px] font-medium text-teal-300/90">PS2 · Top-DRG Audit</span>
            </div>
          </Link>

          <div className="mt-5 space-y-3">
            <p className="px-3 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-400">
              Audit Workflows
            </p>
            <SidebarNav anomalyCount={anomalyCount} />
          </div>
        </div>

        <div className="m-3.5 rounded-xl border border-white/10 bg-white/[0.06] p-3.5 text-[11px] text-slate-200 backdrop-blur-sm">
          <div className="flex items-center gap-1.5 font-semibold text-teal-300">
            <CheckCircle2 className="h-3.5 w-3.5" />
            <span>Privacy Guarantee</span>
          </div>
          <p className="mt-1.5 leading-relaxed text-slate-300">
            Only anonymized IDs (<code className="font-mono text-teal-200">HOSP_001</code>) and peer tiers are shown.
            Real hospital names &amp; CCNs stay excluded.
          </p>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        {/* Refined Top Compliance Strip */}
        <div className="border-b border-amber-200/70 bg-amber-50/85 px-4 py-1.5 text-center text-[11px] font-medium text-amber-900 backdrop-blur dark:border-amber-500/20 dark:bg-amber-500/10 dark:text-amber-200">
          {COMPLIANCE_BANNER_TEXT}
        </div>

        {/* Frosted Top Utility Header */}
        <header className="sticky top-0 z-30 border-b border-slate-200/75 bg-white/85 backdrop-blur-md dark:border-slate-800/80 dark:bg-[#0B1426]/85">
          <div className="flex items-center justify-between gap-3 px-4 py-3 sm:px-6 lg:px-8">
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => setMobileMenuOpen(true)}
                className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 lg:hidden dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                aria-label="Open navigation menu"
              >
                <Menu className="h-4 w-4" />
              </button>
              <div className="flex items-center gap-2 lg:hidden">
                <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-teal-500 to-cyan-600 text-white">
                  <Activity className="h-4 w-4" />
                </div>
                <span className="text-sm font-bold tracking-tight text-slate-900 dark:text-white">MediRate AI</span>
              </div>
              <div className="hidden lg:flex lg:items-center lg:gap-2.5">
                <span className="inline-flex items-center rounded-full border border-teal-200/80 bg-teal-50 px-2.5 py-0.5 text-[11px] font-semibold text-teal-800 dark:border-teal-500/30 dark:bg-teal-500/15 dark:text-teal-300">
                  MS-DRG Payment Transparency
                </span>
                <span className="text-xs text-slate-500 dark:text-slate-400">
                  Public MRF Benchmarking &amp; Anomaly Review Console
                </span>
              </div>
            </div>

            <div className="flex items-center gap-2.5 shrink-0">
              <div className="hidden sm:block">{statusPill}</div>
              <button
                type="button"
                onClick={toggleTheme}
                aria-label={isDark ? "Switch to light audit theme" : "Switch to dark theme"}
                title={isDark ? "Light Audit Theme" : "Dark Theme"}
                className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-slate-200/90 bg-white text-slate-700 shadow-xs transition hover:border-teal-300 hover:bg-teal-50/60 hover:text-teal-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
              >
                {isDark ? <Sun className="h-4 w-4" aria-hidden="true" /> : <Moon className="h-4 w-4" aria-hidden="true" />}
              </button>
            </div>
          </div>
        </header>

        {/* Collapsible Mobile / Tablet Navigation Drawer */}
        {mobileMenuOpen && (
          <div className="fixed inset-0 z-50 flex lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation menu">
            <div
              className="animate-backdrop-in fixed inset-0 bg-slate-950/55 backdrop-blur-xs"
              onClick={() => setMobileMenuOpen(false)}
            />
            <aside className="relative z-10 flex h-full w-72 flex-col bg-gradient-to-b from-[#0B1F3A] via-[#0D2545] to-[#091A30] p-4 text-slate-100 shadow-2xl">
              <div className="flex items-center justify-between border-b border-white/10 pb-3.5">
                <div className="flex items-center gap-2.5">
                  <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-teal-400 to-cyan-500 text-white">
                    <Activity className="h-4 w-4" aria-hidden="true" />
                  </div>
                  <span className="text-sm font-bold text-white">MediRate AI</span>
                </div>
                <button
                  type="button"
                  onClick={() => setMobileMenuOpen(false)}
                  className="rounded-lg border border-white/15 p-1.5 text-slate-200 hover:bg-white/10"
                  aria-label="Close navigation menu"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>

              <div className="mt-4 flex-1 overflow-y-auto">
                <SidebarNav anomalyCount={anomalyCount} onNavigate={() => setMobileMenuOpen(false)} />
              </div>

              <div className="border-t border-white/10 pt-3 space-y-2">
                <div>{statusPill}</div>
                <p className="text-[11px] text-slate-300">
                  Zero PII &bull; Anonymized peer views only.
                </p>
              </div>
            </aside>
          </div>
        )}

        <main className="animate-page-in mx-auto w-full max-w-[1320px] min-w-0 flex-1 px-4 py-6 sm:px-6 lg:px-8">
          <Suspense fallback={null}>
            <BreadcrumbBar />
          </Suspense>
          {children}
        </main>

        {/* Refined Footer Compliance Strip */}
        <footer className="border-t border-slate-200/75 bg-white/75 px-4 py-4 text-xs text-slate-600 backdrop-blur sm:px-6 lg:px-8 dark:border-slate-800/80 dark:bg-[#0B1426]/80 dark:text-slate-300">
          <div className="mx-auto flex max-w-[1320px] flex-col items-start justify-between gap-2 sm:flex-row sm:items-center">
            <p className="text-slate-700 dark:text-slate-300">{COMPLIANCE_BANNER_TEXT}</p>
            <span className="shrink-0 text-[11px] text-slate-500 dark:text-slate-400">
              Anonymized Peer Views Only &bull; Zero Real Hospital Names or CCNs
            </span>
          </div>
        </footer>
      </div>
    </div>
  );
}

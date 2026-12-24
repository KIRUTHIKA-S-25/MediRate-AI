"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  ArrowUpRight,
  Building2,
  CheckCircle2,
  Compass,
  FileSearch,
  ShieldCheck,
  Sparkles,
  TrendingUp,
  X,
} from "lucide-react";
import { PageGuideBanner } from "@/components/PageGuideBanner";
import { TermTooltip } from "@/components/TermTooltip";
import { EmptyStateCard, OverviewSkeleton } from "@/components/UiPrimitives";
import { formatCurrency, formatNumber, formatPercent, severityBadgeClass } from "@/lib/format";

interface OverviewResponse {
  data_source?: "postgres" | "anonymized-snapshot";
  data_provenance?: string;
  kpis: {
    hospitals_analyzed: number;
    total_drg_rows: number;
    valid_rows: number;
    quarantined_rows: number;
    anomalies_flagged: number;
    high_severity_anomalies: number;
    confirmed_leads: number;
    median_pct_of_medicare: number | null;
  };
  top_drgs: Array<{
    ms_drg: string;
    description: string;
    severity_family: string | null;
    severity_tier: string | null;
    benchmark_count: number;
    anomaly_count: number;
    anomaly_density_pct: number;
    median_commercial_rate: number | null;
    median_pct_of_medicare: number | null;
    spend_proxy: number;
  }>;
  heatmap: Array<{
    hospital_anon_id: string;
    state: string | null;
    ms_drg: string;
    median_pct_of_medicare: number | null;
    median_wage_adj_dollars: number | null;
  }>;
  anomaly_breakdown?: Array<{
    anomaly_type: string;
    count: number;
  }>;
  top_leads?: Array<{
    id: string;
    hospital_anon_id: string;
    state: string | null;
    ms_drg: string;
    drg_description: string;
    payer_name: string | null;
    anomaly_type: string;
    severity_score: number;
    ml_anomaly_score: number | null;
    conversion_method: string | null;
    pct_of_medicare: number | null;
    normalized_dollars_per_case: number | null;
    explanation_text: string;
  }>;
}

const SIGNAL_SEMANTIC: Record<string, { stroke: string; dot: string }> = {
  DRG_SEVERITY_INVERSION: { stroke: "#E11D48", dot: "bg-rose-600" },
  PEER_RATE_OUTLIER_HIGH: { stroke: "#D97706", dot: "bg-amber-600" },
  ML_MULTIVARIATE_OUTLIER: { stroke: "#2563EB", dot: "bg-blue-600" },
  CHARGE_COST_DISCONNECT: { stroke: "#E11D48", dot: "bg-rose-600" },
  PEER_RATE_OUTLIER_LOW: { stroke: "#64748B", dot: "bg-slate-500" },
};

const FALLBACK_SEMANTIC = [
  { stroke: "#2563EB", dot: "bg-blue-600" },
  { stroke: "#D97706", dot: "bg-amber-600" },
  { stroke: "#E11D48", dot: "bg-rose-600" },
  { stroke: "#64748B", dot: "bg-slate-500" },
];

function heatCellClass(pct: number | null): string {
  if (pct === null) {
    return "bg-slate-100 text-slate-400 border-slate-200 dark:bg-slate-900/60 dark:text-slate-600 dark:border-slate-800";
  }
  if (pct >= 350) {
    return "bg-rose-50 text-rose-800 border-rose-200 hover:bg-rose-100 dark:bg-rose-500/20 dark:text-rose-200 dark:border-rose-500/40";
  }
  if (pct >= 250) {
    return "bg-amber-50 text-amber-800 border-amber-200 hover:bg-amber-100 dark:bg-amber-500/20 dark:text-amber-200 dark:border-amber-500/35";
  }
  if (pct >= 150) {
    return "bg-blue-50 text-blue-800 border-blue-200 hover:bg-blue-100 dark:bg-blue-500/20 dark:text-blue-200 dark:border-blue-500/30";
  }
  return "bg-emerald-50 text-emerald-800 border-emerald-200 hover:bg-emerald-100 dark:bg-emerald-500/15 dark:text-emerald-200 dark:border-emerald-500/30";
}

const SIGNAL_LABELS: Record<string, string> = {
  ML_MULTIVARIATE_OUTLIER: "ML Multivariate Outlier",
  PEER_RATE_OUTLIER_HIGH: "Peer Rate Outlier (High)",
  PEER_RATE_OUTLIER_LOW: "Peer Rate Outlier (Low)",
  DRG_SEVERITY_INVERSION: "DRG Severity Inversion",
  CHARGE_COST_DISCONNECT: "Charge / Cost Disconnect",
  NEGOTIATED_EXCEEDS_GROSS: "Negotiated Exceeds Gross",
  CASH_EXCEEDS_COMMERCIAL_MEDIAN: "Cash Exceeds Commercial",
  ACTUAL_ALLOWED_DIVERGENCE_HIGH: "2026 Allowed > Contracted",
  ACTUAL_ALLOWED_DIVERGENCE_LOW: "2026 Allowed < Contracted",
  STOPLOSS_OR_OUTLIER_DISPERSION: "Stop-Loss Dispersion (2026)",
};

function formatSignalName(raw: string): string {
  return (
    SIGNAL_LABELS[raw] ||
    raw
      .replace(/_/g, " ")
      .toLowerCase()
      .replace(/\b\w/g, (c) => c.toUpperCase())
  );
}

export default function OverviewPage() {
  const [data, setData] = useState<OverviewResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [stateFilter, setStateFilter] = useState<"ALL" | "CA" | "TX">("ALL");
  const [hoveredSignal, setHoveredSignal] = useState<string | null>(null);
  const [quickStartDismissed, setQuickStartDismissed] = useState(false);

  useEffect(() => {
    try {
      setQuickStartDismissed(localStorage.getItem("medirate_quickstart_dismissed") === "1");
    } catch {
      // ignore
    }
  }, []);

  const dismissQuickStart = () => {
    setQuickStartDismissed(true);
    try {
      localStorage.setItem("medirate_quickstart_dismissed", "1");
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    fetch("/api/overview")
      .then(async (res) => {
        const json = await res.json();
        if (!res.ok) throw new Error(json.error || "Failed to load overview");
        return json as OverviewResponse;
      })
      .then(setData)
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load overview"));
  }, []);

  const matrix = useMemo(() => {
    if (!data) {
      return {
        hospitals: [] as Array<{ id: string; state: string | null }>,
        drgs: [] as string[],
        lookup: new Map<string, number | null>(),
      };
    }
    const filteredRows =
      stateFilter === "ALL" ? data.heatmap : data.heatmap.filter((r) => r.state === stateFilter);

    const hospStateMap = new Map<string, string | null>();
    const drgSet = new Set<string>();
    const lookup = new Map<string, number | null>();
    for (const row of filteredRows) {
      hospStateMap.set(row.hospital_anon_id, row.state);
      drgSet.add(row.ms_drg);
      lookup.set(`${row.hospital_anon_id}|${row.ms_drg}`, row.median_pct_of_medicare);
    }
    const hospitals = Array.from(hospStateMap.entries())
      .map(([id, state]) => ({ id, state }))
      .sort((a, b) => a.id.localeCompare(b.id));
    const drgs = Array.from(drgSet).sort();
    return { hospitals, drgs, lookup };
  }, [data, stateFilter]);

  const donutSegments = useMemo(() => {
    const items = data?.anomaly_breakdown ?? [];
    const total = items.reduce((s, x) => s + x.count, 0) || 1;
    const radius = 52;
    const circumference = 2 * Math.PI * radius;
    let offset = 0;
    return {
      total,
      radius,
      circumference,
      segments: items.map((item, idx) => {
        const frac = item.count / total;
        const dash = frac * circumference;
        const color =
          SIGNAL_SEMANTIC[item.anomaly_type] ?? FALLBACK_SEMANTIC[idx % FALLBACK_SEMANTIC.length];
        const seg = {
          ...item,
          pct: Math.round(frac * 1000) / 10,
          dashArray: `${dash} ${circumference - dash}`,
          dashOffset: -offset,
          color,
        };
        offset += dash;
        return seg;
      }),
    };
  }, [data]);

  if (error) {
    return (
      <div className="clinical-card rounded-2xl border-rose-200 p-6 text-sm text-rose-700 dark:border-rose-500/30 dark:text-rose-200">
        <div className="flex items-center gap-2 font-semibold">
          <AlertCircle className="h-4 w-4" /> Database Connection Notice
        </div>
        <p className="mt-1 opacity-90">{error}</p>
        <p className="mt-2 text-xs text-slate-600 dark:text-slate-300">
          Set <code className="rounded bg-slate-100 px-1.5 py-0.5 dark:bg-slate-900">DATABASE_URL</code> and run{" "}
          <code className="rounded bg-slate-100 px-1.5 py-0.5 dark:bg-slate-900">python -m src.db.sync_to_postgres</code> to populate Neon/Supabase.
        </p>
      </div>
    );
  }

  if (!data) {
    return <OverviewSkeleton />;
  }

  const { kpis, top_drgs } = data;
  const maxDrgFlags = Math.max(1, ...top_drgs.slice(0, 8).map((d) => d.anomaly_count));
  const validRatePct = kpis.total_drg_rows > 0 ? (kpis.valid_rows / kpis.total_drg_rows) * 100 : 0;
  const highHeatPairs = matrix.hospitals.reduce((acc, h) => {
    return (
      acc +
      matrix.drgs.filter((d) => {
        const v = matrix.lookup.get(`${h.id}|${d}`);
        return v !== null && v !== undefined && v >= 250;
      }).length
    );
  }, 0);
  const topDrgLeader = top_drgs[0];

  return (
    <div className="space-y-6">
      <PageGuideBanner
        pageKey="overview"
        whatThisAnswers="Which inpatient procedures carry the steepest hospital markups over Medicare, and how peer hospitals compare after adjusting for local wages."
        topAction="Click any DRG code in the table or matrix below to inspect its peer spread and outlier drivers."
      />

      {/* Dismissible 3-Step Judge Quick-Start Bar */}
      {!quickStartDismissed && (
        <section className="clinical-card rounded-2xl p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 pb-3">
            <div className="flex items-center gap-2">
              <Compass className="h-4 w-4 text-blue-600 dark:text-blue-400" />
              <span className="text-xs font-bold uppercase tracking-wider text-slate-800 dark:text-slate-200">
                30-Second Judge Quick-Start
              </span>
            </div>
            <button
              type="button"
              onClick={dismissQuickStart}
              className="inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium text-slate-500 hover:bg-slate-100 hover:text-slate-800 dark:hover:bg-slate-800 dark:hover:text-slate-200"
              aria-label="Dismiss Quick-Start bar"
            >
              <X className="h-3.5 w-3.5" /> Dismiss
            </button>
          </div>
          <div className="grid grid-cols-1 gap-2.5 md:grid-cols-3">
            <Link
              href="/drg-explorer?drg=871"
              className="clinical-subcard group flex items-center justify-between gap-3 rounded-xl px-3.5 py-2.5 text-xs transition hover:border-blue-300 hover:bg-blue-50/50 dark:hover:border-blue-500/40"
            >
              <div>
                <span className="text-[10px] font-bold uppercase tracking-wider text-blue-600 dark:text-blue-400">
                  Step 1
                </span>
                <p className="font-semibold text-slate-900 dark:text-white">
                  Click a Top DRG (e.g. 871 Sepsis)
                </p>
              </div>
              <ArrowRight className="h-4 w-4 shrink-0 text-slate-400 transition group-hover:translate-x-0.5 group-hover:text-blue-600" />
            </Link>

            <Link
              href="/anomalies?drg=177&auto_open=1"
              className="clinical-subcard group flex items-center justify-between gap-3 rounded-xl px-3.5 py-2.5 text-xs transition hover:border-blue-300 hover:bg-blue-50/50 dark:hover:border-blue-500/40"
            >
              <div>
                <span className="text-[10px] font-bold uppercase tracking-wider text-blue-600 dark:text-blue-400">
                  Step 2
                </span>
                <p className="font-semibold text-slate-900 dark:text-white">
                  Open any Flagged Lead&apos;s Audit Dossier
                </p>
              </div>
              <ArrowRight className="h-4 w-4 shrink-0 text-slate-400 transition group-hover:translate-x-0.5 group-hover:text-blue-600" />
            </Link>

            <Link
              href="/sandbox?drg=871"
              className="clinical-subcard group flex items-center justify-between gap-3 rounded-xl px-3.5 py-2.5 text-xs transition hover:border-blue-300 hover:bg-blue-50/50 dark:hover:border-blue-500/40"
            >
              <div>
                <span className="text-[10px] font-bold uppercase tracking-wider text-blue-600 dark:text-blue-400">
                  Step 3
                </span>
                <p className="font-semibold text-slate-900 dark:text-white">
                  Stress-test it in What-If Sandbox
                </p>
              </div>
              <ArrowRight className="h-4 w-4 shrink-0 text-slate-400 transition group-hover:translate-x-0.5 group-hover:text-blue-600" />
            </Link>
          </div>
        </section>
      )}

      {/* Header Card */}
      <section className="clinical-card overflow-hidden rounded-2xl bg-gradient-to-br from-white via-teal-50/30 to-sky-50/40 p-6 dark:from-[#0E1729] dark:via-[#0D1E35] dark:to-[#0C1D30]">
        <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-center">
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-teal-200/80 bg-teal-50/90 px-2.5 py-0.5 text-[11px] font-medium text-teal-800 dark:border-teal-500/30 dark:bg-teal-500/15 dark:text-teal-300">
                <Sparkles className="h-3 w-3" />
                {data.data_provenance || "CMS FY2025 IPPS + California & Texas Hospital MRFs"}
              </span>
              <span className="rounded-full border border-emerald-200/80 bg-emerald-50/90 px-2.5 py-0.5 text-[11px] font-medium text-emerald-700 dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-300">
                100% Anonymized Views
              </span>
            </div>
            <h1 className="text-2xl font-bold tracking-tight text-[#0B1F3A] dark:text-white">
              Executive Overview &amp; Top-DRG Payment Landscape
            </h1>
            <p className="max-w-3xl text-sm leading-relaxed text-slate-600 dark:text-slate-300">
              Normalized commercial <TermTooltip term="MS-DRG" /> rates converted to $/case and benchmarked against{" "}
              <TermTooltip term="Wage Index" label="wage-adjusted" /> hospital peers using{" "}
              <TermTooltip term="MAD Robust Z-Score" label="robust z-scores" /> and CMS baselines.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 shrink-0">
            <Link
              href="/inspector"
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200/90 bg-white px-4 py-2 text-xs font-semibold text-slate-700 shadow-xs transition hover:border-teal-300 hover:bg-teal-50/50 hover:text-teal-800 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              <FileSearch className="h-3.5 w-3.5 text-teal-600 dark:text-teal-400" />
              Test Messy MRF
            </Link>
            <Link
              href="/anomalies"
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-teal-600 to-cyan-600 px-4 py-2 text-xs font-semibold text-white shadow-sm shadow-teal-600/20 transition hover:from-teal-700 hover:to-cyan-700"
            >
              Explore {formatNumber(kpis.anomalies_flagged)} Leads <ArrowUpRight className="h-3.5 w-3.5" />
            </Link>
          </div>
        </div>
      </section>

      {/* KPI Strip */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <div className="clinical-card clinical-card-hover rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs font-medium text-slate-600 dark:text-slate-300">
            <span>Hospitals MRF</span>
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-teal-50 text-teal-700 dark:bg-teal-500/15 dark:text-teal-300">
              <Building2 className="h-3.5 w-3.5" aria-hidden="true" />
            </div>
          </div>
          <p className="mt-2.5 text-2xl font-bold text-[#0B1F3A] tabular-nums dark:text-white">
            {formatNumber(kpis.hospitals_analyzed)}
          </p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Masked in 20-hospital CA/TX cohort
          </p>
        </div>

        <div className="clinical-card clinical-card-hover rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs font-medium text-slate-600 dark:text-slate-300">
            <span>DRG Rows Audited</span>
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300">
              <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
            </div>
          </div>
          <p className="mt-2.5 text-2xl font-bold text-[#0B1F3A] tabular-nums dark:text-white">
            {formatNumber(kpis.total_drg_rows)}
          </p>
          <p className="mt-1 text-xs text-slate-500 tabular-nums dark:text-slate-400">
            {validRatePct.toFixed(1)}% clean &bull; {formatNumber(kpis.quarantined_rows)} unconvertible/quarantined
          </p>
        </div>

        <div className="clinical-card clinical-card-hover rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs font-medium text-slate-600 dark:text-slate-300">
            <span>Anomalies Flagged</span>
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-rose-50 text-rose-700 dark:bg-rose-500/15 dark:text-rose-300">
              <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
            </div>
          </div>
          <p className="mt-2.5 text-2xl font-bold text-[#0B1F3A] tabular-nums dark:text-white">
            {formatNumber(kpis.anomalies_flagged)}
          </p>
          <p className="mt-1 text-xs font-medium text-rose-600 tabular-nums dark:text-rose-300">
            {formatNumber(kpis.high_severity_anomalies)} high-confidence leads
          </p>
        </div>

        <div className="clinical-card clinical-card-hover rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs font-medium text-slate-600 dark:text-slate-300">
            <span>Median % Medicare</span>
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-amber-50 text-amber-700 dark:bg-amber-500/15 dark:text-amber-300">
              <TrendingUp className="h-3.5 w-3.5" aria-hidden="true" />
            </div>
          </div>
          <p className="mt-2.5 text-2xl font-bold text-teal-700 tabular-nums dark:text-teal-300">
            {formatPercent(kpis.median_pct_of_medicare)}
          </p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">vs. 100% CMS IPPS baseline</p>
        </div>

        <div className="clinical-card clinical-card-hover rounded-2xl p-4">
          <div className="flex items-center justify-between text-xs font-medium text-slate-600 dark:text-slate-300">
            <span>Confirmed Leads</span>
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300">
              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
            </div>
          </div>
          <p className="mt-2.5 text-2xl font-bold text-emerald-700 tabular-nums dark:text-emerald-400">
            {formatNumber(kpis.confirmed_leads)}
          </p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">Auditor-verified dispositions</p>
        </div>
      </div>

      {/* Signal Breakdown & Spotlight */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <section className="clinical-card rounded-2xl p-5 lg:col-span-5">
          <div>
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              {kpis.anomalies_flagged > 0
                ? `${formatNumber(kpis.anomalies_flagged)} Flagged Contracts Across ${top_drgs.length} Top MS-DRGs`
                : "Detection Signal Composition"}
            </h2>
            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
              Each slice shows why contracts triggered audit review across rules &amp; IsolationForest.
            </p>
          </div>

          <div className="mt-4 flex flex-col items-center gap-5 sm:flex-row">
            <div className="relative flex h-36 w-36 shrink-0 items-center justify-center">
              <svg viewBox="0 0 132 132" className="h-36 w-36 -rotate-90">
                <circle
                  cx="66"
                  cy="66"
                  r={donutSegments.radius}
                  fill="none"
                  className="stroke-slate-100 dark:stroke-slate-800"
                  strokeWidth="14"
                />
                {donutSegments.segments.map((seg) => {
                  const isActive = hoveredSignal === seg.anomaly_type;
                  const dimmed = hoveredSignal !== null && !isActive;
                  return (
                    <circle
                      key={seg.anomaly_type}
                      cx="66"
                      cy="66"
                      r={donutSegments.radius}
                      fill="none"
                      stroke={seg.color.stroke}
                      strokeWidth={isActive ? "17" : "14"}
                      strokeOpacity={dimmed ? 0.3 : 1}
                      strokeDasharray={seg.dashArray}
                      strokeDashoffset={seg.dashOffset}
                      strokeLinecap="butt"
                      className="cursor-pointer transition-all duration-200"
                      onMouseEnter={() => setHoveredSignal(seg.anomaly_type)}
                      onMouseLeave={() => setHoveredSignal(null)}
                    />
                  );
                })}
              </svg>
              <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center">
                {(() => {
                  const active = donutSegments.segments.find((s) => s.anomaly_type === hoveredSignal);
                  return active ? (
                    <>
                      <span className="text-lg font-bold text-slate-900 tabular-nums dark:text-white">
                        {active.pct}%
                      </span>
                      <span className="max-w-[5rem] truncate text-[10px] font-medium text-blue-600 dark:text-blue-400">
                        {formatNumber(active.count)} flags
                      </span>
                    </>
                  ) : (
                    <>
                      <span className="text-xl font-bold text-slate-900 tabular-nums dark:text-white">
                        {formatNumber(kpis.anomalies_flagged)}
                      </span>
                      <span className="text-[10px] uppercase tracking-wider text-slate-500 dark:text-slate-400">
                        Total Flags
                      </span>
                    </>
                  );
                })()}
              </div>
            </div>

            <div className="w-full space-y-2">
              {donutSegments.segments.map((seg) => (
                <Link
                  key={seg.anomaly_type}
                  href={`/anomalies?anomaly_type=${encodeURIComponent(seg.anomaly_type)}`}
                  onMouseEnter={() => setHoveredSignal(seg.anomaly_type)}
                  onMouseLeave={() => setHoveredSignal(null)}
                  className={`flex items-center justify-between rounded-lg border px-3 py-2 text-xs transition-all ${
                    hoveredSignal === seg.anomaly_type
                      ? "border-blue-300 bg-blue-50/70 dark:border-blue-500/50 dark:bg-slate-800/80"
                      : "border-slate-200 bg-slate-50/60 hover:border-slate-300 dark:border-slate-800 dark:bg-slate-900/50"
                  }`}
                >
                  <div className="flex items-center gap-2 min-w-0">
                    <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${seg.color.dot}`} />
                    <span className="truncate font-medium text-slate-800 dark:text-slate-200">
                      {formatSignalName(seg.anomaly_type)}
                    </span>
                  </div>
                  <div className="ml-2 flex items-center gap-1.5 shrink-0 tabular-nums">
                    <span className="font-semibold text-slate-900 dark:text-white">{formatNumber(seg.count)}</span>
                    <span className="text-[11px] text-slate-500 dark:text-slate-400">({seg.pct}%)</span>
                  </div>
                </Link>
              ))}
              {donutSegments.segments.length === 0 && (
                <p className="text-xs text-slate-500">No anomaly signals recorded yet.</p>
              )}
            </div>
          </div>

          <div className="mt-5 border-t border-slate-200 pt-4 dark:border-slate-800">
            <p className="mb-2.5 text-xs font-semibold text-slate-700 dark:text-slate-300">
              Highest Anomaly Volume MS-DRGs (Click to open Flagged Leads)
            </p>
            <div className="space-y-2">
              {top_drgs.slice(0, 5).map((d) => (
                <Link
                  key={d.ms_drg}
                  href={`/anomalies?drg=${d.ms_drg}`}
                  className="group flex items-center gap-2.5 text-xs"
                >
                  <span className="w-16 font-mono font-semibold text-blue-700 group-hover:underline dark:text-blue-400">
                    DRG {d.ms_drg}
                  </span>
                  <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                    <div
                      className="h-full rounded-full bg-blue-600 dark:bg-blue-500"
                      style={{ width: `${Math.max(4, (d.anomaly_count / maxDrgFlags) * 100)}%` }}
                    />
                  </div>
                  <span className="w-16 text-right font-medium text-slate-700 tabular-nums dark:text-slate-300">
                    {d.anomaly_count} flags
                  </span>
                </Link>
              ))}
            </div>
          </div>
        </section>

        {/* High-Priority Spotlight */}
        <section className="clinical-card rounded-2xl p-5 lg:col-span-7">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                High-Priority Investigation Leads
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Ranked by composite statistical z-score and ML IsolationForest score.
              </p>
            </div>
            <Link
              href="/anomalies"
              className="text-xs font-semibold text-blue-600 hover:underline dark:text-blue-400"
            >
              View full queue &rarr;
            </Link>
          </div>

          <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
            {(data.top_leads ?? []).map((lead) => (
              <Link
                key={lead.id}
                href={`/anomalies?hospital=${encodeURIComponent(lead.hospital_anon_id)}&drg=${lead.ms_drg}&auto_open=1`}
                className="clinical-subcard group flex flex-col justify-between rounded-xl p-3.5 transition hover:border-blue-300 hover:bg-blue-50/30 dark:hover:border-blue-500/40"
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs font-semibold text-slate-900 dark:text-white">
                      {lead.hospital_anon_id} {lead.state ? `(${lead.state})` : ""} &bull; DRG {lead.ms_drg}
                    </span>
                    <span
                      className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold tabular-nums ${severityBadgeClass(
                        lead.severity_score
                      )}`}
                    >
                      Score {lead.severity_score.toFixed(0)}
                    </span>
                  </div>
                  <p className="mt-1 truncate text-[11px] text-slate-600 dark:text-slate-300">
                    {lead.drg_description}
                  </p>
                  <p className="mt-2 line-clamp-2 text-xs leading-relaxed text-slate-700 dark:text-slate-300">
                    {lead.explanation_text}
                  </p>
                </div>

                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-2 text-[11px] dark:border-slate-800">
                  <span className="truncate font-semibold text-blue-700 dark:text-blue-400">
                    {lead.payer_name || "Commercial"}
                  </span>
                  <div className="flex items-center gap-1.5 tabular-nums">
                    {lead.conversion_method && (
                      <span className="rounded border border-slate-200 bg-white px-1.5 py-0.5 font-mono text-[10px] text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300">
                        {lead.conversion_method}
                      </span>
                    )}
                    {lead.pct_of_medicare !== null && (
                      <span className="font-semibold text-rose-700 dark:text-rose-400">
                        {lead.pct_of_medicare.toFixed(0)}% MCR
                      </span>
                    )}
                  </div>
                </div>
              </Link>
            ))}
            {(data.top_leads ?? []).length === 0 && (
              <div className="col-span-2">
                <EmptyStateCard
                  title="No spotlight leads available"
                  description="Populate benchmarks and run anomaly detection to see prioritized leads."
                />
              </div>
            )}
          </div>
        </section>
      </div>

      {/* Top DRGs Table */}
      <section className="clinical-card overflow-hidden rounded-2xl">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-3.5 dark:border-slate-800">
          <div className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-blue-600 dark:text-blue-400" aria-hidden="true" />
            <div>
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                {topDrgLeader
                  ? `DRG ${topDrgLeader.ms_drg} Leads Cohort Risk with ${formatNumber(topDrgLeader.anomaly_count)} Flags (${formatPercent(topDrgLeader.median_pct_of_medicare)} Medicare)`
                  : "Top MS-DRGs by Anomaly Activity & Spend Weight"}
              </h2>
              <p className="text-[11px] text-slate-600 dark:text-slate-300">
                Each row summarizes commercial rates normalized to $/case across all hospital peers.
              </p>
            </div>
          </div>
          <span className="text-xs text-slate-600 dark:text-slate-300">Click any DRG to open Flagged Leads</span>
        </div>
        <div className="max-h-[60vh] overflow-auto">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 z-10 border-b border-slate-200 bg-slate-50/95 text-slate-700 backdrop-blur dark:border-slate-800 dark:bg-slate-900/95 dark:text-slate-300">
              <tr>
                <th className="px-4 py-2.5 font-semibold">MS-DRG</th>
                <th className="px-4 py-2.5 font-semibold">Clinical Description</th>
                <th className="px-4 py-2.5 font-semibold">Severity</th>
                <th className="px-4 py-2.5 text-right font-semibold">Benchmarks</th>
                <th className="px-4 py-2.5 text-right font-semibold">Median Rate</th>
                <th className="px-4 py-2.5 text-right font-semibold">% Medicare</th>
                <th className="px-4 py-2.5 text-right font-semibold">Flags</th>
                <th className="px-4 py-2.5 text-right font-semibold">Density</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
              {top_drgs.map((drg) => (
                <tr key={drg.ms_drg} className="transition-colors hover:bg-blue-50/40 dark:hover:bg-slate-800/40">
                  <td className="px-4 py-2.5 font-mono font-semibold whitespace-nowrap">
                    <div className="flex items-center gap-2">
                      <Link
                        href={`/anomalies?drg=${drg.ms_drg}`}
                        className="text-blue-700 hover:underline dark:text-blue-400"
                        title={`View flagged leads for DRG ${drg.ms_drg}`}
                      >
                        DRG {drg.ms_drg}
                      </Link>
                      <Link
                        href={`/drg-explorer?drg=${drg.ms_drg}`}
                        aria-label={`Inspect peer spread for DRG ${drg.ms_drg}`}
                        title="Inspect peer distribution chart"
                        className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[10px] font-medium text-slate-700 hover:border-blue-300 hover:text-blue-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
                      >
                        Spread
                      </Link>
                    </div>
                  </td>
                  <td className="max-w-md truncate px-4 py-2.5 text-slate-800 dark:text-slate-200">
                    {drg.description}
                  </td>
                  <td className="px-4 py-2.5 text-slate-600 dark:text-slate-300">{drg.severity_tier || "—"}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums text-slate-700 dark:text-slate-300">
                    {formatNumber(drg.benchmark_count)}
                  </td>
                  <td className="px-4 py-2.5 text-right font-semibold tabular-nums text-slate-900 dark:text-white">
                    {formatCurrency(drg.median_commercial_rate)}
                  </td>
                  <td className="px-4 py-2.5 text-right tabular-nums text-slate-700 dark:text-slate-200">
                    {formatPercent(drg.median_pct_of_medicare)}
                  </td>
                  <td className="px-4 py-2.5 text-right font-semibold tabular-nums">
                    <Link
                      href={`/anomalies?drg=${drg.ms_drg}`}
                      className="text-amber-800 hover:underline dark:text-amber-300"
                    >
                      {formatNumber(drg.anomaly_count)}
                    </Link>
                  </td>
                  <td className="px-4 py-2.5 text-right tabular-nums">
                    <span className="inline-block min-w-[3.5rem] rounded-md border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-center text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200">
                      {formatPercent(drg.anomaly_density_pct)}
                    </span>
                  </td>
                </tr>
              ))}
              {top_drgs.length === 0 && (
                <tr>
                  <td colSpan={8} className="px-4 py-8">
                    <EmptyStateCard
                      title="No DRG benchmarks found"
                      description="Run normalization and peer benchmarking to view top MS-DRG rankings."
                    />
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* Anonymized Hospital x DRG Heatmap Matrix */}
      <section className="clinical-card overflow-hidden rounded-2xl">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-3.5 dark:border-slate-800">
          <div>
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              {highHeatPairs > 0
                ? `${highHeatPairs} Hospital–DRG Pairs Exceed 250% of Medicare`
                : "Anonymized Hospital × MS-DRG Price Matrix"}
            </h2>
            <p className="text-[11px] text-slate-600 dark:text-slate-300">
              Click any hospital row, DRG column, or cell to jump straight to its filtered Flagged Leads.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-xs dark:border-slate-700 dark:bg-slate-900" role="group" aria-label="Filter matrix by state">
              {(["ALL", "CA", "TX"] as const).map((st) => (
                <button
                  key={st}
                  type="button"
                  aria-pressed={stateFilter === st}
                  onClick={() => setStateFilter(st)}
                  className={`rounded-md px-2.5 py-1 font-medium transition ${
                    stateFilter === st
                      ? "bg-blue-600 text-white shadow-xs"
                      : "text-slate-700 hover:text-slate-900 dark:text-slate-300 dark:hover:text-white"
                  }`}
                >
                  {st === "ALL" ? "All States" : st}
                </button>
              ))}
            </div>
            <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
              <span className="rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-200">
                &lt;150% Normal
              </span>
              <span className="rounded border border-blue-200 bg-blue-50 px-1.5 py-0.5 text-blue-800 dark:border-blue-500/30 dark:bg-blue-500/20 dark:text-blue-200">
                150–249%
              </span>
              <span className="rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-amber-800 dark:border-amber-500/35 dark:bg-amber-500/20 dark:text-amber-200">
                250–349% Mod
              </span>
              <span className="rounded border border-rose-200 bg-rose-50 px-1.5 py-0.5 text-rose-800 dark:border-rose-500/40 dark:bg-rose-500/20 dark:text-rose-200">
                &ge;350% High
              </span>
            </div>
          </div>
        </div>
        <div className="max-h-[60vh] overflow-auto p-4">
          {matrix.hospitals.length === 0 ? (
            <EmptyStateCard
              title="No hospitals match this state filter"
              description={`No anonymized heatmap benchmarks found for state '${stateFilter}'.`}
              onReset={() => setStateFilter("ALL")}
              resetLabel="Show All States"
            />
          ) : (
            <table className="w-full border-separate border-spacing-1 text-xs">
              <thead className="sticky top-0 z-10 bg-white/95 backdrop-blur dark:bg-[#0f172a]/95">
                <tr>
                  <th className="px-2 py-1 text-left font-semibold text-slate-700 dark:text-slate-300">Hospital</th>
                  {matrix.drgs.map((drg) => (
                    <th
                      key={drg}
                      className="px-2 py-1 text-center font-mono font-semibold text-slate-700 whitespace-nowrap dark:text-slate-300"
                    >
                      <Link
                        href={`/anomalies?drg=${drg}`}
                        className="hover:text-blue-700 hover:underline dark:hover:text-blue-400"
                        title={`Filter Flagged Leads for DRG ${drg}`}
                      >
                        DRG {drg}
                      </Link>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {matrix.hospitals.map((h) => (
                  <tr key={h.id}>
                    <td className="px-2 py-1 font-mono font-semibold text-slate-900 whitespace-nowrap dark:text-slate-200">
                      <Link
                        href={`/anomalies?hospital=${encodeURIComponent(h.id)}`}
                        className="text-blue-700 hover:underline dark:text-blue-400"
                        title={`View all Flagged Leads for ${h.id}`}
                      >
                        {h.id}
                      </Link>
                      {h.state && (
                        <span className="ml-1.5 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                          {h.state}
                        </span>
                      )}
                    </td>
                    {matrix.drgs.map((drg) => {
                      const val = matrix.lookup.get(`${h.id}|${drg}`) ?? null;
                      return (
                        <td
                          key={drg}
                          className={`rounded-md border px-2 py-1.5 text-center font-medium tabular-nums transition ${heatCellClass(
                            val
                          )}`}
                        >
                          <Link
                            href={`/anomalies?hospital=${encodeURIComponent(h.id)}&drg=${drg}`}
                            className="block w-full"
                            title={`Open Flagged Leads for ${h.id} × DRG ${drg}`}
                          >
                            {val !== null ? `${val.toFixed(0)}%` : "—"}
                          </Link>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </section>
    </div>
  );
}

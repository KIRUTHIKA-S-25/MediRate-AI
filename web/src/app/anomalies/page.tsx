"use client";

import React, { Suspense, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { AlertTriangle, CheckCircle2, FileText, RotateCcw, ShieldAlert, Sparkles } from "lucide-react";
import { AuditDossierDrawer, type DossierAnomaly } from "@/components/AuditDossierDrawer";
import { PageGuideBanner } from "@/components/PageGuideBanner";
import { TermTooltip } from "@/components/TermTooltip";
import { EmptyStateCard, SkeletonBox, TablePageSkeleton } from "@/components/UiPrimitives";
import {
  formatCurrency,
  formatNumber,
  formatPercent,
  getStabilityBadge,
  reviewStatusBadgeClass,
  reviewStatusLabel,
  severityBadgeClass,
  severityTierLabel,
} from "@/lib/format";
import { REVIEW_STATUSES } from "@/lib/schemas";

interface AnomaliesResponse {
  items: DossierAnomaly[];
  pagination: { total: number; page: number; page_size: number; total_pages: number };
  facets: {
    drgs: string[];
    hospitals?: string[];
    peer_groups: string[];
    anomaly_types: string[];
    conversion_methods: string[];
  };
}

interface PresetConfig {
  id: string;
  label: string;
  story: string;
  apply: {
    drg: string;
    anomalyType: string;
    minSeverity: number;
    minStability?: number;
  };
}

const INVESTIGATION_PRESETS: PresetConfig[] = [
  {
    id: "high_confidence",
    label: "All High-Confidence Leads",
    story: "Showing highest-severity anomalies (score ≥ 75) where statistical z-scores and ML signals strongly agree.",
    apply: { drg: "", anomalyType: "", minSeverity: 75, minStability: undefined },
  },
  {
    id: "sepsis_joint",
    label: "Sepsis (871) & Joint (470) Spikes",
    story: "Focusing on Medicare's two highest-spend inpatient MS-DRGs: Septicemia (871) and Joint Replacement (470).",
    apply: { drg: "871,470", anomalyType: "", minSeverity: 0, minStability: undefined },
  },
  {
    id: "severity_inversions",
    label: "Severity Tier Inversions",
    story: "Exposing contracts where sicker MCC episodes are priced lower than milder CC or non-CC episodes.",
    apply: { drg: "", anomalyType: "DRG_SEVERITY_INVERSION", minSeverity: 0, minStability: undefined },
  },
  {
    id: "paid_gaps_2026",
    label: "2026 Contracted vs. Paid Gaps",
    story: "Filtering for contracts where 2026 actual allowed claims diverge sharply from posted negotiated rates.",
    apply: {
      drg: "",
      anomalyType: "ACTUAL_ALLOWED_DIVERGENCE_HIGH,ACTUAL_ALLOWED_DIVERGENCE_LOW,STOPLOSS_OR_OUTLIER_DISPERSION",
      minSeverity: 0,
      minStability: undefined,
    },
  },
  {
    id: "assumption_proof",
    label: "Assumption-Proof Only",
    story: "Isolating robust anomalies that survive what-if LOS/CCR sensitivity stress-testing without flipping.",
    apply: { drg: "", anomalyType: "", minSeverity: 0, minStability: 0.85 },
  },
];

function AnomaliesContent() {
  const searchParams = useSearchParams();
  const [drg, setDrg] = useState(searchParams.get("drg") || "");
  const [hospital, setHospital] = useState(searchParams.get("hospital") || "");
  const [peerGroup, setPeerGroup] = useState(searchParams.get("peer_group") || "");
  const [anomalyType, setAnomalyType] = useState(searchParams.get("anomaly_type") || "");
  const [convMethod, setConvMethod] = useState(searchParams.get("conversion_method") || "");
  const [reviewStatus, setReviewStatus] = useState(searchParams.get("review_status") || "");
  const [minSeverity, setMinSeverity] = useState(() => Number(searchParams.get("min_severity")) || 0);
  const [minStability, setMinStability] = useState<number | undefined>(() => {
    const raw = searchParams.get("min_stability");
    return raw ? Number(raw) : undefined;
  });
  const [activePreset, setActivePreset] = useState<string | null>(searchParams.get("preset") || null);
  const [page, setPage] = useState(() => Math.max(1, Number(searchParams.get("page")) || 1));
  const autoOpen = searchParams.get("auto_open") === "1";
  const [didAutoOpen, setDidAutoOpen] = useState(false);

  const [data, setData] = useState<AnomaliesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [drawerAnomaly, setDrawerAnomaly] = useState<DossierAnomaly | null>(null);
  const [error, setError] = useState<string | null>(null);

  const spString = searchParams.toString();
  useEffect(() => {
    const sp = new URLSearchParams(spString);
    setDrg(sp.get("drg") || "");
    setHospital(sp.get("hospital") || "");
    setPeerGroup(sp.get("peer_group") || "");
    setAnomalyType(sp.get("anomaly_type") || "");
    setConvMethod(sp.get("conversion_method") || "");
    setReviewStatus(sp.get("review_status") || "");
    setMinSeverity(Number(sp.get("min_severity")) || 0);
    const stab = sp.get("min_stability");
    setMinStability(stab ? Number(stab) : undefined);
    setActivePreset(sp.get("preset") || null);
    setPage(Math.max(1, Number(sp.get("page")) || 1));
  }, [spString]);

  useEffect(() => {
    const next = new URLSearchParams();
    if (drg) next.set("drg", drg);
    if (hospital) next.set("hospital", hospital);
    if (peerGroup) next.set("peer_group", peerGroup);
    if (anomalyType) next.set("anomaly_type", anomalyType);
    if (convMethod) next.set("conversion_method", convMethod);
    if (reviewStatus) next.set("review_status", reviewStatus);
    if (minSeverity > 0) next.set("min_severity", String(minSeverity));
    if (minStability !== undefined) next.set("min_stability", String(minStability));
    if (activePreset) next.set("preset", activePreset);
    if (page > 1) next.set("page", String(page));
    const qs = next.toString();
    const targetUrl = qs ? `/anomalies?${qs}` : "/anomalies";
    if (typeof window !== "undefined" && `${window.location.pathname}${window.location.search}` !== targetUrl) {
      window.history.replaceState(null, "", targetUrl);
    }
  }, [drg, hospital, peerGroup, anomalyType, convMethod, reviewStatus, minSeverity, minStability, activePreset, page]);

  const loadAnomalies = useCallback(async () => {
    setLoading(true);
    const params = new URLSearchParams();
    if (drg) params.set("drg", drg);
    if (hospital) params.set("hospital", hospital);
    if (peerGroup) params.set("peer_group", peerGroup);
    if (anomalyType) params.set("anomaly_type", anomalyType);
    if (convMethod) params.set("conversion_method", convMethod);
    if (reviewStatus) params.set("review_status", reviewStatus);
    if (minSeverity > 0) params.set("min_severity", String(minSeverity));
    if (minStability !== undefined) params.set("min_stability", String(minStability));
    params.set("page", String(page));
    params.set("page_size", "25");

    try {
      const res = await fetch(`/api/anomalies?${params.toString()}`);
      const json = await res.json();
      if (!res.ok) throw new Error(json.error || "Failed to load anomalies");
      const typed = json as AnomaliesResponse;
      setData(typed);
      setDrawerAnomaly((prev) => {
        if (prev) return typed.items.find((i) => i.id === prev.id) ?? prev;
        if (autoOpen && !didAutoOpen && typed.items.length > 0) {
          setDidAutoOpen(true);
          return typed.items[0];
        }
        return null;
      });
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load anomalies");
    } finally {
      setLoading(false);
    }
  }, [drg, hospital, peerGroup, anomalyType, convMethod, reviewStatus, minSeverity, minStability, page, autoOpen, didAutoOpen]);

  useEffect(() => {
    loadAnomalies();
  }, [loadAnomalies]);

  const applyPreset = (preset: PresetConfig) => {
    if (activePreset === preset.id) {
      resetFilters();
      return;
    }
    setActivePreset(preset.id);
    setDrg(preset.apply.drg);
    setHospital("");
    setAnomalyType(preset.apply.anomalyType);
    setMinSeverity(preset.apply.minSeverity);
    setMinStability(preset.apply.minStability);
    setPeerGroup("");
    setConvMethod("");
    setReviewStatus("");
    setPage(1);
  };

  const hasFilters = Boolean(
    drg || hospital || peerGroup || anomalyType || convMethod || reviewStatus || minSeverity > 0 || minStability !== undefined
  );
  const resetFilters = () => {
    setActivePreset(null);
    setDrg("");
    setHospital("");
    setPeerGroup("");
    setAnomalyType("");
    setConvMethod("");
    setReviewStatus("");
    setMinSeverity(0);
    setMinStability(undefined);
    setPage(1);
  };

  const currentStory = INVESTIGATION_PRESETS.find((p) => p.id === activePreset)?.story;

  if (!data && loading && !error) {
    return <TablePageSkeleton cards={0} rows={10} />;
  }

  return (
    <div className="space-y-5">
      <PageGuideBanner
        pageKey="anomalies"
        whatThisAnswers="Which hospital-payer contracts exhibit unusually high charges, severity inversions, or statistical/ML outliers that merit auditor review."
        topAction="Pick a Curated Investigation Preset below or click any row to inspect its step-by-step math Audit Dossier."
      />

      <section className="clinical-card rounded-2xl p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-5 w-5 text-amber-600 dark:text-amber-400" />
              <h1 className="text-xl font-bold text-slate-900 dark:text-white">
                Flagged Leads &amp; Audit Dossier Triage
              </h1>
            </div>
            <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
              Each flagged contract shows risk tier, <TermTooltip term="MAD Robust Z-Score" /> sensitivity stability,
              and Medicare multiple. Hover badges for raw decimals or click a row for full math lineage.
            </p>
          </div>
          {hasFilters && (
            <button
              type="button"
              onClick={resetFilters}
              className="inline-flex items-center gap-1 rounded-xl bg-blue-600 px-3 py-1.5 text-xs font-medium text-white shadow-xs hover:bg-blue-700"
            >
              <RotateCcw className="h-3.5 w-3.5" /> Reset Filters
            </button>
          )}
        </div>

        {/* One-Click Curated Investigation Presets */}
        <div className="border-t border-slate-200 pt-3.5 dark:border-slate-800">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            <Sparkles className="h-3.5 w-3.5 text-blue-600 dark:text-blue-400" />
            Curated Investigation Presets
          </div>
          <div className="mt-2 flex flex-wrap gap-2">
            {INVESTIGATION_PRESETS.map((preset) => {
              const isSelected = activePreset === preset.id;
              return (
                <button
                  key={preset.id}
                  type="button"
                  aria-pressed={isSelected}
                  onClick={() => applyPreset(preset)}
                  className={`rounded-full border px-3 py-1.5 text-xs font-medium transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 ${
                    isSelected
                      ? "border-blue-600 bg-blue-600 text-white shadow-xs"
                      : "border-slate-200 bg-slate-50 text-slate-700 hover:border-blue-300 hover:bg-blue-50/60 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                  }`}
                >
                  {preset.label}
                </button>
              );
            })}
          </div>
          {currentStory && (
            <p className="mt-2.5 rounded-lg border border-blue-200 bg-blue-50/70 px-3 py-2 text-xs text-blue-800 dark:border-blue-500/30 dark:bg-blue-500/10 dark:text-blue-200">
              <strong className="font-semibold">Active Story:</strong> {currentStory}
            </p>
          )}
        </div>
      </section>

      {/* Granular Filter Bar */}
      <div className="clinical-card grid grid-cols-1 gap-2.5 rounded-2xl p-4 sm:grid-cols-2 lg:grid-cols-7">
        <select
          aria-label="Filter by MS-DRG"
          value={drg.includes(",") ? "" : drg}
          onChange={(e) => {
            setActivePreset(null);
            setDrg(e.target.value);
            setPage(1);
          }}
          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
        >
          <option value="">{drg.includes(",") ? `DRGs: ${drg}` : "All MS-DRGs"}</option>
          {data?.facets.drgs.map((d) => (
            <option key={d} value={d}>
              DRG {d}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by Anonymized Hospital"
          value={hospital}
          onChange={(e) => {
            setActivePreset(null);
            setHospital(e.target.value);
            setPage(1);
          }}
          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
        >
          <option value="">All Hospitals</option>
          {(data?.facets.hospitals ?? []).map((h) => (
            <option key={h} value={h}>
              {h}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by Peer Group"
          value={peerGroup}
          onChange={(e) => {
            setActivePreset(null);
            setPeerGroup(e.target.value);
            setPage(1);
          }}
          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
        >
          <option value="">All Peer Groups</option>
          {data?.facets.peer_groups.map((pg) => (
            <option key={pg} value={pg}>
              {pg}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by Anomaly Signal Type"
          value={anomalyType.includes(",") ? "" : anomalyType}
          onChange={(e) => {
            setActivePreset(null);
            setAnomalyType(e.target.value);
            setPage(1);
          }}
          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
        >
          <option value="">{anomalyType.includes(",") ? "Multiple Signal Types" : "All Anomaly Types"}</option>
          {data?.facets.anomaly_types.map((t) => (
            <option key={t} value={t}>
              {t}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by Normalization Method"
          value={convMethod}
          onChange={(e) => {
            setActivePreset(null);
            setConvMethod(e.target.value);
            setPage(1);
          }}
          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
        >
          <option value="">All Methods</option>
          {data?.facets.conversion_methods.map((m) => (
            <option key={m} value={m}>
              {m}
            </option>
          ))}
        </select>

        <select
          aria-label="Filter by Triage Disposition"
          value={reviewStatus}
          onChange={(e) => {
            setReviewStatus(e.target.value);
            setPage(1);
          }}
          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
        >
          <option value="">All Triage Statuses</option>
          {REVIEW_STATUSES.map((st) => (
            <option key={st} value={st}>
              {reviewStatusLabel(st)}
            </option>
          ))}
        </select>

        <div className="flex items-center gap-2">
          <label htmlFor="min-sev-input" className="shrink-0 text-xs font-medium text-slate-700 dark:text-slate-300">
            Min Sev:
          </label>
          <input
            id="min-sev-input"
            aria-label="Minimum severity score"
            type="number"
            min={0}
            max={100}
            value={minSeverity}
            onChange={(e) => {
              setActivePreset(null);
              setMinSeverity(Number(e.target.value) || 0);
              setPage(1);
            }}
            className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-900 tabular-nums dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
          />
        </div>
      </div>

      {error && (
        <div className="clinical-card rounded-2xl border-rose-200 p-4 text-xs text-rose-700 dark:border-rose-500/30 dark:text-rose-200">
          {error}
        </div>
      )}

      {/* Full-Width Interactive Anomaly Queue */}
      <div className="clinical-card overflow-hidden rounded-2xl">
        <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3 text-xs text-slate-600 dark:border-slate-800 dark:text-slate-400">
          <span className="font-semibold text-slate-900 dark:text-slate-200">
            {data ? `${formatNumber(data.pagination.total)} matching lead(s)` : "Loading..."}
          </span>
          {data && (
            <div className="flex items-center gap-2 tabular-nums">
              <button
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="rounded-md border border-slate-200 bg-white px-2.5 py-1 text-slate-700 hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
              >
                Prev
              </button>
              <span>
                Page {data.pagination.page} / {data.pagination.total_pages}
              </span>
              <button
                disabled={page >= data.pagination.total_pages}
                onClick={() => setPage((p) => p + 1)}
                className="rounded-md border border-slate-200 bg-white px-2.5 py-1 text-slate-700 hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
              >
                Next
              </button>
            </div>
          )}
        </div>

        <div className="max-h-[68vh] overflow-auto">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 z-10 border-b border-slate-200 bg-slate-50/95 text-[11px] uppercase tracking-wider text-slate-500 backdrop-blur dark:border-slate-800 dark:bg-slate-900/95 dark:text-slate-400">
              <tr>
                <th className="px-4 py-3 font-semibold">Hospital</th>
                <th className="px-3.5 py-3 font-semibold">
                  <TermTooltip term="MS-DRG" />
                </th>
                <th className="px-3.5 py-3 font-semibold">Payer</th>
                <th className="px-3.5 py-3 font-semibold">Signal</th>
                <th className="px-3.5 py-3 text-right font-semibold">$/Case</th>
                <th className="px-3.5 py-3 text-right font-semibold">% MCR</th>
                <th className="px-3.5 py-3 text-center font-semibold">Risk</th>
                <th className="px-3.5 py-3 text-center font-semibold">Stability</th>
                <th className="px-3.5 py-3 font-semibold">Status</th>
                <th className="px-4 py-3 text-right font-semibold">Dossier</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100/90 dark:divide-slate-800/70">
              {loading && (
                <tr>
                  <td colSpan={10} className="p-5 space-y-2.5">
                    <SkeletonBox className="h-10 w-full" />
                    <SkeletonBox className="h-10 w-full" />
                    <SkeletonBox className="h-10 w-full" />
                  </td>
                </tr>
              )}
              {!loading &&
                data?.items.map((item) => {
                  const stability = getStabilityBadge(
                    item.sensitivity_stability_score,
                    item.math_trace.conversion_method
                  );
                  const readableSignal = item.anomaly_type
                    .replace(/_/g, " ")
                    .toLowerCase()
                    .replace(/\b\w/g, (c) => c.toUpperCase())
                    .replace("Drg ", "DRG ")
                    .replace("Ml ", "ML ");
                  const readableMethod = (item.math_trace.conversion_method || "CASE_RATE")
                    .replace(/_/g, " ")
                    .toLowerCase()
                    .replace(/\b\w/g, (c) => c.toUpperCase());
                  const statsHover = [
                    `Composite Score: ${item.severity_score.toFixed(1)}/100`,
                    item.math_trace.peer_robust_z !== null && item.math_trace.peer_robust_z !== undefined
                      ? `Robust Z: ${item.math_trace.peer_robust_z >= 0 ? "+" : ""}${item.math_trace.peer_robust_z.toFixed(2)}`
                      : null,
                    item.ml_anomaly_score !== null ? `ML Score: ${item.ml_anomaly_score.toFixed(1)}/100` : null,
                  ]
                    .filter(Boolean)
                    .join(" • ");

                  return (
                    <tr
                      key={item.id}
                      tabIndex={0}
                      role="button"
                      aria-label={`Inspect audit dossier for ${item.hospital_anon_id} DRG ${item.ms_drg} ${item.payer_name || ""}`}
                      onClick={() => setDrawerAnomaly(item)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          setDrawerAnomaly(item);
                        }
                      }}
                      className="cursor-pointer transition-colors hover:bg-teal-50/45 focus-visible:bg-teal-50/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-teal-600 dark:hover:bg-slate-800/50 dark:focus-visible:bg-slate-800/60"
                    >
                      <td className="px-4 py-3.5 font-mono font-semibold text-[#0B1F3A] whitespace-nowrap dark:text-white">
                        {item.hospital_anon_id}
                      </td>
                      <td className="px-3.5 py-3.5 whitespace-nowrap">
                        <span className="rounded-md bg-teal-50 px-2 py-0.5 font-mono font-semibold text-teal-800 dark:bg-teal-500/15 dark:text-teal-300">
                          DRG {item.ms_drg}
                        </span>
                      </td>
                      <td
                        className="max-w-[130px] truncate px-3.5 py-3.5 text-slate-700 dark:text-slate-300"
                        title={item.payer_name || ""}
                      >
                        {item.payer_name}
                      </td>
                      <td className="max-w-[190px] px-3.5 py-3.5">
                        <span
                          className="block truncate font-semibold text-slate-800 dark:text-slate-100"
                          title={item.anomaly_type}
                        >
                          {readableSignal}
                        </span>
                        <span className="block truncate text-[11px] text-slate-500 dark:text-slate-400">
                          {readableMethod}
                        </span>
                      </td>
                      <td className="px-3.5 py-3.5 text-right font-bold tabular-nums text-[#0B1F3A] whitespace-nowrap dark:text-white">
                        {formatCurrency(item.math_trace.normalized_dollars_per_case)}
                      </td>
                      <td className="px-3.5 py-3.5 text-right font-semibold tabular-nums text-slate-700 whitespace-nowrap dark:text-slate-300">
                        {formatPercent(item.math_trace.pct_of_medicare)}
                      </td>
                      <td className="px-3.5 py-3.5 text-center whitespace-nowrap">
                        <span
                          title={statsHover}
                          className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${severityBadgeClass(
                            item.severity_score
                          )}`}
                        >
                          <span
                            className={`h-1.5 w-1.5 rounded-full ${
                              item.severity_score >= 75
                                ? "bg-rose-600"
                                : item.severity_score >= 45
                                ? "bg-amber-600"
                                : "bg-slate-600"
                            }`}
                          />
                          {severityTierLabel(item.severity_score)}
                        </span>
                      </td>
                      <td className="px-2.5 py-2.5 text-center whitespace-nowrap">
                        <span
                          title={stability.detail}
                          className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                            stability.isStable
                              ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-200"
                              : "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/15 dark:text-amber-200"
                          }`}
                        >
                          {stability.isStable ? (
                            <CheckCircle2 className="h-3 w-3 shrink-0" aria-hidden="true" />
                          ) : (
                            <ShieldAlert className="h-3 w-3 shrink-0" aria-hidden="true" />
                          )}
                          {stability.label}
                        </span>
                      </td>
                      <td className="px-2.5 py-2.5 whitespace-nowrap">
                        <span
                          className={`inline-block rounded-md border px-2 py-0.5 text-[10px] font-semibold ${reviewStatusBadgeClass(
                            item.review_status
                          )}`}
                        >
                          {reviewStatusLabel(item.review_status)}
                        </span>
                      </td>
                      <td className="px-2.5 py-2.5 text-right whitespace-nowrap">
                        <span className="inline-flex items-center gap-1 rounded-md border border-blue-200 bg-blue-50 px-2 py-0.5 text-[11px] font-semibold text-blue-700 dark:border-blue-500/30 dark:bg-blue-500/10 dark:text-blue-200">
                          <FileText className="h-3 w-3" aria-hidden="true" /> View
                        </span>
                      </td>
                    </tr>
                  );
                })}
              {!loading && data && data.items.length === 0 && (
                <tr>
                  <td colSpan={10} className="p-6">
                    <EmptyStateCard
                      title="No anomaly leads match these filters"
                      description="Try clearing the preset or DRG filters to inspect all flagged hospital leads."
                      onReset={resetFilters}
                    />
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <AuditDossierDrawer
        anomaly={drawerAnomaly}
        onClose={() => setDrawerAnomaly(null)}
        onSaved={loadAnomalies}
      />
    </div>
  );
}

export default function AnomaliesPage() {
  return (
    <Suspense fallback={<TablePageSkeleton cards={0} rows={10} />}>
      <AnomaliesContent />
    </Suspense>
  );
}

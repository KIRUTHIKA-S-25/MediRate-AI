"use client";

import React, { Suspense, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { Activity, AlertTriangle, ArrowUpRight, Layers } from "lucide-react";
import { PageGuideBanner } from "@/components/PageGuideBanner";
import { RateHoverCard, type RateHoverDetails } from "@/components/RateHoverCard";
import { TermTooltip } from "@/components/TermTooltip";
import { EmptyStateCard, TablePageSkeleton } from "@/components/UiPrimitives";
import { formatCurrency, formatNumber, formatPercent } from "@/lib/format";

interface DrgExplorerResponse {
  drg: string;
  catalog: {
    ms_drg: string;
    description: string;
    mdc: string | null;
    relative_weight: number | null;
    gmlos: number | null;
    amlos: number | null;
    severity_family: string | null;
    severity_tier: string | null;
  } | null;
  available_drgs: Array<{ ms_drg: string; description: string }>;
  peer_distribution: Array<{
    benchmark_id: string;
    hospital_anon_id: string;
    state: string | null;
    teaching_status: string | null;
    payer_name: string;
    rate_category: string;
    peer_group: string;
    normalized_dollars_per_case: number;
    conversion_method: string | null;
    raw_rate?: number | null;
    conversion_multiplier?: number | null;
    wage_adj_dollars: number | null;
    medicare_benchmark: number | null;
    pct_of_medicare: number | null;
    peer_median: number | null;
    peer_mad?: number | null;
    peer_robust_z: number | null;
  }>;
  severity_chain: Array<{
    hospital_anon_id: string;
    payer_name: string;
    ms_drg: string;
    severity_tier: string | null;
    normalized_dollars_per_case: number;
    conversion_method: string | null;
    is_inverted: boolean;
  }>;
  paid_vs_contracted: Array<{
    hospital_anon_id: string;
    payer_name: string;
    conversion_method: string | null;
    normalized_dollars_per_case: number;
    median_allowed_2026: number;
    p10_allowed_2026: number | null;
    p90_allowed_2026: number | null;
    claim_count_2026: number | null;
  }>;
}

const FEATURED_DRGS = ["871", "470", "291", "064", "177", "190", "329"];

function DrgExplorerContent() {
  const searchParams = useSearchParams();
  const initialDrg = searchParams.get("drg") || "871";
  const [drg, setDrg] = useState(initialDrg);
  const [data, setData] = useState<DrgExplorerResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showAllRows, setShowAllRows] = useState(false);
  const [hoveredDot, setHoveredDot] = useState<DrgExplorerResponse["peer_distribution"][number] | null>(null);

  const spDrg = searchParams.get("drg") || "871";
  useEffect(() => {
    setDrg(spDrg);
  }, [spDrg]);

  useEffect(() => {
    if (typeof window !== "undefined") {
      const targetUrl = drg ? `/drg-explorer?drg=${encodeURIComponent(drg)}` : "/drg-explorer";
      if (`${window.location.pathname}${window.location.search}` !== targetUrl) {
        window.history.replaceState(null, "", targetUrl);
      }
    }
  }, [drg]);

  useEffect(() => {
    fetch(`/api/drg-explorer/${encodeURIComponent(drg)}`)
      .then(async (res) => {
        const json = await res.json();
        if (!res.ok) throw new Error(json.error || "Failed to load DRG explorer");
        return json as DrgExplorerResponse;
      })
      .then((loaded) => {
        setData(loaded);
        setError(null);
      })
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load DRG explorer"));
  }, [drg]);

  const displayedDistribution = useMemo(() => {
    const rows = data?.peer_distribution ?? [];
    if (showAllRows || rows.length <= 24) return rows;
    const sorted = [...rows].sort(
      (a, b) => Math.abs(b.peer_robust_z ?? 0) - Math.abs(a.peer_robust_z ?? 0)
    );
    return sorted.slice(0, 24).sort(
      (a, b) =>
        (b.wage_adj_dollars ?? b.normalized_dollars_per_case) -
        (a.wage_adj_dollars ?? a.normalized_dollars_per_case)
    );
  }, [data, showAllRows]);

  const refPeerMedian = data?.peer_distribution.find((r) => r.peer_median)?.peer_median ?? null;
  const refPeerMad = data?.peer_distribution.find((r) => r.peer_mad && r.peer_mad > 0)?.peer_mad ?? null;
  const refMedicare = data?.peer_distribution.find((r) => r.medicare_benchmark)?.medicare_benchmark ?? null;
  const refAnomalyThreshold = useMemo(() => {
    if (!refPeerMedian) return null;
    if (refPeerMad && refPeerMad > 0) {
      return refPeerMedian + (3.5 * refPeerMad) / 0.6745;
    }
    return refPeerMedian * 2.5;
  }, [refPeerMedian, refPeerMad]);

  const swarmPlot = useMemo(() => {
    const rows = data?.peer_distribution ?? [];
    const hospitals = Array.from(new Set(rows.map((r) => r.hospital_anon_id))).sort();
    const vals = rows.map((r) => r.wage_adj_dollars ?? r.normalized_dollars_per_case).sort((a, b) => a - b);
    const p25 = vals.length ? vals[Math.floor(vals.length * 0.25)] : 0;
    const p75 = vals.length ? vals[Math.floor(vals.length * 0.75)] : 0;
    const xMax = Math.max(
      10_000,
      ...(vals.length ? [vals[vals.length - 1]] : [0]),
      refPeerMedian ?? 0,
      refMedicare ?? 0,
      refAnomalyThreshold ?? 0
    );

    const hospOver25x = new Set<string>();
    const outlierCount = rows.filter((r) => Math.abs(r.peer_robust_z ?? 0) > 3.5).length;
    for (const r of rows) {
      const val = r.wage_adj_dollars ?? r.normalized_dollars_per_case;
      if (refPeerMedian && val > refPeerMedian * 2.5) {
        hospOver25x.add(r.hospital_anon_id);
      }
    }
    return { hospitals, p25, p75, xMax, hospOver25xCount: hospOver25x.size, outlierCount };
  }, [data, refPeerMedian, refMedicare, refAnomalyThreshold]);

  const maxWageAdj = Math.max(
    1,
    ...displayedDistribution.map((r) => r.wage_adj_dollars ?? r.normalized_dollars_per_case),
    ...(data?.peer_distribution.map((r) => r.peer_median ?? 0) ?? [0])
  );

  const hoverDetail: RateHoverDetails | null = hoveredDot
    ? {
        hospitalAnonId: hoveredDot.hospital_anon_id,
        peerGroup: hoveredDot.peer_group,
        state: hoveredDot.state,
        payerName: hoveredDot.payer_name,
        normalizedDollars: hoveredDot.normalized_dollars_per_case,
        conversionMethod: hoveredDot.conversion_method,
        rawRate: hoveredDot.raw_rate,
        conversionMultiplier: hoveredDot.conversion_multiplier,
        pctOfMedicare: hoveredDot.pct_of_medicare,
        isOutlier: Math.abs(hoveredDot.peer_robust_z ?? 0) > 3.5,
        outlierReason:
          Math.abs(hoveredDot.peer_robust_z ?? 0) > 3.5
            ? `Flagged Outlier (z=${hoveredDot.peer_robust_z?.toFixed(1)})`
            : undefined,
      }
    : null;

  const shortTitle = data?.catalog?.description
    ? data.catalog.description
        .toLowerCase()
        .replace(/\b\w/g, (c) => c.toUpperCase())
        .slice(0, 42)
    : `MS-DRG ${drg}`;

  const chartHeadline =
    swarmPlot.hospOver25xCount > 0
      ? `${shortTitle} (DRG ${drg}): ${swarmPlot.hospOver25xCount} hospital${
          swarmPlot.hospOver25xCount > 1 ? "s" : ""
        } price >2.5× wage-adjusted peer median`
      : swarmPlot.outlierCount > 0
      ? `${shortTitle} (DRG ${drg}): ${swarmPlot.outlierCount} payer contracts exceed anomaly threshold`
      : `${shortTitle} (DRG ${drg}): ${data?.peer_distribution.length ?? 0} payer rates cluster within peer norms`;

  if (!data && !error) {
    return <TablePageSkeleton cards={6} rows={7} />;
  }

  return (
    <div className="space-y-6">
      <PageGuideBanner
        pageKey="drg_explorer"
        whatThisAnswers="How every hospital prices a single MS-DRG across payers, whether sicker tiers cost less than milder tiers (inversions), and how contracted rates compare with 2026 allowed claims."
        topAction="Use the quick-jump DRG pills below and hover points on the Strip Plot to inspect dollar conversion math."
      />
      <section className="clinical-card rounded-2xl p-6">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex items-center gap-2">
              <Activity className="h-5 w-5 text-blue-600 dark:text-blue-400" />
              <h1 className="text-xl font-bold text-slate-900 dark:text-white">
                Severity &amp; 2026 Reality Explorer
              </h1>
            </div>
            <p className="text-sm text-slate-600 dark:text-slate-400">
              Inspect wage-adjusted commercial distributions, Medicare IPPS baselines, severity-family coherence, and
              2026 allowed-amount spreads.
            </p>
            <div className="flex flex-wrap items-center gap-1.5 pt-1">
              <span className="text-[11px] font-medium text-slate-500 dark:text-slate-400">Quick Jump:</span>
              {FEATURED_DRGS.map((code) => (
                <button
                  key={code}
                  type="button"
                  onClick={() => setDrg(code)}
                  className={`rounded-lg border px-2 py-0.5 font-mono text-xs transition ${
                    drg === code
                      ? "border-blue-600 bg-blue-600 text-white shadow-xs"
                      : "border-slate-200 bg-slate-50 text-slate-700 hover:border-slate-300 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300"
                  }`}
                >
                  DRG {code}
                </button>
              ))}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Select MS-DRG"
              value={drg}
              onChange={(e) => setDrg(e.target.value)}
              className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
            >
              {data?.available_drgs.length ? (
                data.available_drgs.map((d) => (
                  <option key={d.ms_drg} value={d.ms_drg}>
                    {d.ms_drg} — {d.description.slice(0, 48)}
                  </option>
                ))
              ) : (
                <>
                  <option value="871">871 — Septicemia w MCC</option>
                  <option value="470">470 — Major Joint Replacement w/o MCC</option>
                  <option value="291">291 — Heart Failure w MCC</option>
                  <option value="064">064 — Intracranial Hemorrhage w MCC</option>
                </>
              )}
            </select>
            <Link
              href={`/anomalies?drg=${drg}`}
              className="inline-flex items-center gap-1 rounded-xl bg-blue-600 px-3.5 py-2 text-xs font-medium text-white shadow-xs hover:bg-blue-700"
            >
              DRG Flags <ArrowUpRight className="h-3.5 w-3.5" />
            </Link>
          </div>
        </div>
      </section>

      {error && (
        <div className="clinical-card rounded-2xl border-rose-200 p-4 text-xs text-rose-700 dark:border-rose-500/30 dark:text-rose-200">
          {error}
        </div>
      )}

      {data?.catalog && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <div className="clinical-card rounded-xl p-3.5 text-xs">
            <p className="text-slate-500 dark:text-slate-400">
              <TermTooltip term="MS-DRG" />
            </p>
            <p className="mt-1 font-mono text-base font-bold text-blue-600 dark:text-blue-400">
              DRG {data.catalog.ms_drg}
            </p>
            <p className="mt-0.5 truncate text-[11px] text-slate-500">{data.catalog.description}</p>
          </div>
          <div className="clinical-card rounded-xl p-3.5 text-xs">
            <p className="text-slate-500 dark:text-slate-400">Relative Weight</p>
            <p className="mt-1 text-base font-bold text-slate-900 tabular-nums dark:text-white">
              {data.catalog.relative_weight?.toFixed(4) ?? "—"}
            </p>
          </div>
          <div className="clinical-card rounded-xl p-3.5 text-xs">
            <p className="text-slate-500 dark:text-slate-400">
              <TermTooltip term="GMLOS" /> / <TermTooltip term="AMLOS" />
            </p>
            <p className="mt-1 text-base font-bold text-slate-900 tabular-nums dark:text-white">
              {data.catalog.gmlos ?? "—"}d / {data.catalog.amlos ?? "—"}d
            </p>
          </div>
          <div className="clinical-card rounded-xl p-3.5 text-xs">
            <p className="text-slate-500 dark:text-slate-400">Severity Family</p>
            <p className="mt-1 font-mono text-base font-semibold text-slate-800 dark:text-slate-200">
              {data.catalog.severity_family || "—"}
            </p>
          </div>
          <div className="clinical-card rounded-xl p-3.5 text-xs">
            <p className="text-slate-500 dark:text-slate-400">Peer Median (W-Adj)</p>
            <p className="mt-1 text-base font-bold text-amber-600 tabular-nums dark:text-amber-400">
              {formatCurrency(refPeerMedian)}
            </p>
          </div>
          <div className="clinical-card rounded-xl p-3.5 text-xs">
            <p className="text-slate-500 dark:text-slate-400">Medicare Expected</p>
            <p className="mt-1 text-base font-bold text-emerald-600 tabular-nums dark:text-emerald-400">
              {formatCurrency(refMedicare)}
            </p>
          </div>
        </div>
      )}

      {/* Insight-First Peer Strip Plot with Annotated Reference Lines & Custom Hover Card */}
      {data && swarmPlot.hospitals.length > 0 && (
        <section className="clinical-card rounded-2xl p-5">
          <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold text-slate-900 dark:text-white">{chartHeadline}</h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Each dot is one hospital-payer rate normalized to dollars per case (shaded band = P25–P75 IQR{" "}
                {formatCurrency(swarmPlot.p25)}–{formatCurrency(swarmPlot.p75)}).
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-600 dark:text-slate-300">
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-full bg-emerald-600" /> Medicare Expected
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-full bg-amber-600" /> Peer Median
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-full bg-rose-600" /> Anomaly Threshold / Outlier
              </span>
            </div>
          </div>

          <div className="clinical-subcard rounded-xl p-3">
            <svg
              viewBox={`0 0 760 ${Math.max(170, swarmPlot.hospitals.length * 38 + 64)}`}
              className="h-auto w-full"
            >
              {(() => {
                const W = 760;
                const padL = 92;
                const padR = 28;
                const padT = 32;
                const rowH = 38;
                const H = Math.max(170, swarmPlot.hospitals.length * rowH + 64);
                const sx = (v: number) =>
                  padL + (Math.min(v, swarmPlot.xMax) / swarmPlot.xMax) * (W - padL - padR);
                const ticks = [0, 0.25, 0.5, 0.75, 1];
                return (
                  <>
                    <rect
                      x={sx(swarmPlot.p25)}
                      y={padT}
                      width={Math.max(2, sx(swarmPlot.p75) - sx(swarmPlot.p25))}
                      height={H - padT - 28}
                      fill="rgba(37, 99, 235, 0.07)"
                    />

                    {ticks.map((t) => {
                      const vx = sx(t * swarmPlot.xMax);
                      return (
                        <g key={t}>
                          <line
                            x1={vx}
                            y1={padT}
                            x2={vx}
                            y2={H - 28}
                            className="stroke-slate-200 dark:stroke-slate-800"
                            strokeDasharray="3 3"
                          />
                          <text
                            x={vx}
                            y={H - 10}
                            textAnchor="middle"
                            className="fill-slate-500 dark:fill-slate-400"
                            fontSize="10"
                          >
                            {formatCurrency(t * swarmPlot.xMax)}
                          </text>
                        </g>
                      );
                    })}

                    {/* Annotated Reference Lines */}
                    {refMedicare && (
                      <g>
                        <line
                          x1={sx(refMedicare)}
                          y1={padT}
                          x2={sx(refMedicare)}
                          y2={H - 28}
                          stroke="#059669"
                          strokeWidth="1.75"
                          strokeDasharray="4 3"
                        />
                        <text
                          x={sx(refMedicare)}
                          y={14}
                          textAnchor="middle"
                          fill="#059669"
                          fontSize="9.5"
                          fontWeight="600"
                        >
                          Medicare Expected
                        </text>
                      </g>
                    )}
                    {refPeerMedian && (
                      <g>
                        <line
                          x1={sx(refPeerMedian)}
                          y1={padT}
                          x2={sx(refPeerMedian)}
                          y2={H - 28}
                          stroke="#D97706"
                          strokeWidth="1.75"
                          strokeDasharray="4 3"
                        />
                        <text
                          x={sx(refPeerMedian)}
                          y={24}
                          textAnchor="middle"
                          fill="#D97706"
                          fontSize="9.5"
                          fontWeight="600"
                        >
                          Peer Median
                        </text>
                      </g>
                    )}
                    {refAnomalyThreshold && (
                      <g>
                        <line
                          x1={sx(refAnomalyThreshold)}
                          y1={padT}
                          x2={sx(refAnomalyThreshold)}
                          y2={H - 28}
                          stroke="#E11D48"
                          strokeWidth="1.5"
                          strokeDasharray="2 3"
                        />
                        <text
                          x={Math.min(W - 56, sx(refAnomalyThreshold))}
                          y={14}
                          textAnchor="middle"
                          fill="#E11D48"
                          fontSize="9.5"
                          fontWeight="600"
                        >
                          Anomaly Threshold
                        </text>
                      </g>
                    )}

                    {/* Rows per Hospital */}
                    {swarmPlot.hospitals.map((hosp, idx) => {
                      const cyBase = padT + idx * rowH + rowH / 2;
                      const hRows = data.peer_distribution.filter((r) => r.hospital_anon_id === hosp);
                      return (
                        <g key={hosp}>
                          <line
                            x1={padL}
                            y1={cyBase}
                            x2={W - padR}
                            y2={cyBase}
                            className="stroke-slate-200 dark:stroke-slate-800"
                            strokeWidth="1"
                          />
                          <text
                            x={padL - 10}
                            y={cyBase + 4}
                            textAnchor="end"
                            className="fill-slate-700 dark:fill-slate-300"
                            fontSize="11"
                            fontFamily="monospace"
                          >
                            {hosp}
                          </text>
                          {hRows.map((pt, j) => {
                            const val = pt.wage_adj_dollars ?? pt.normalized_dollars_per_case;
                            const isOut = Math.abs(pt.peer_robust_z ?? 0) > 3.5;
                            const jitter = ((j % 5) - 2) * 3.5;
                            const active = hoveredDot?.benchmark_id === pt.benchmark_id;
                            return (
                              <circle
                                key={pt.benchmark_id}
                                cx={sx(val)}
                                cy={cyBase + jitter}
                                r={active ? 6.5 : isOut ? 4.5 : 3.5}
                                fill={isOut ? "#E11D48" : pt.rate_category === "cash" ? "#059669" : "#2563EB"}
                                fillOpacity={active ? 1 : 0.78}
                                stroke={active ? "#0F172A" : "none"}
                                strokeWidth={1.5}
                                className="cursor-pointer transition-all"
                                onMouseEnter={() => setHoveredDot(pt)}
                                onMouseLeave={() => setHoveredDot(null)}
                              />
                            );
                          })}
                        </g>
                      );
                    })}
                  </>
                );
              })()}
            </svg>

            <RateHoverCard detail={hoverDetail} />
          </div>
        </section>
      )}

      {/* Peer Distribution Bar Comparison */}
      <section className="clinical-card rounded-2xl p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              Ranked Payer Contracts for DRG {drg} ({formatNumber(data?.peer_distribution.length ?? 0)} contracts)
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Each horizontal bar shows wage-adjusted $/case versus the amber Peer Median reference line.
            </p>
          </div>
          {data && data.peer_distribution.length > 24 && (
            <button
              type="button"
              onClick={() => setShowAllRows((v) => !v)}
              className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
            >
              {showAllRows
                ? "Show Top 24 Extremes"
                : `Show All ${formatNumber(data.peer_distribution.length)} Contracts`}
            </button>
          )}
        </div>

        {!data || displayedDistribution.length === 0 ? (
          <EmptyStateCard
            title={`No peer benchmarks found for DRG ${drg}`}
            description="Select another high-volume MS-DRG or reset to DRG 871."
            onReset={() => setDrg("871")}
            resetLabel="Reset to DRG 871"
          />
        ) : (
          <div className="space-y-2.5">
            {displayedDistribution.map((row) => {
              const val = row.wage_adj_dollars ?? row.normalized_dollars_per_case;
              const widthPct = Math.max(4, Math.min(100, (val / maxWageAdj) * 100));
              const isOutlier = Math.abs(row.peer_robust_z ?? 0) > 3.5;
              const peerMarkerPct =
                row.peer_median && maxWageAdj > 0 ? Math.min(99, (row.peer_median / maxWageAdj) * 100) : null;
              return (
                <div key={row.benchmark_id} className="space-y-1 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-slate-800 dark:text-slate-200">
                      {row.hospital_anon_id}{" "}
                      {row.state && <span className="text-slate-500">({row.state})</span>} &bull;{" "}
                      <span className="font-sans text-slate-700 dark:text-slate-300">{row.payer_name}</span>
                      {row.conversion_method && (
                        <span className="ml-2 rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[10px] text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-400">
                          {row.conversion_method}
                        </span>
                      )}
                    </span>
                    <span className="flex items-center gap-2 tabular-nums text-slate-600 dark:text-slate-300">
                      <span
                        className={
                          isOutlier
                            ? "font-semibold text-rose-600 dark:text-rose-400"
                            : "font-semibold text-slate-900 dark:text-white"
                        }
                      >
                        {formatCurrency(val)}
                      </span>
                      <span>&bull; {formatPercent(row.pct_of_medicare)} MCR</span>
                      <span
                        title={`MAD Robust Z: ${row.peer_robust_z?.toFixed(2) ?? "N/A"}`}
                        className={`rounded-full border px-1.5 py-0.5 text-[10px] font-semibold ${
                          isOutlier
                            ? "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-300"
                            : "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-300"
                        }`}
                      >
                        {isOutlier ? "Outlier" : "Norm"}
                      </span>
                    </span>
                  </div>
                  <div className="relative h-2.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                    <div
                      className={`h-full rounded-full transition-all ${
                        row.rate_category === "cash"
                          ? "bg-emerald-600"
                          : isOutlier
                          ? "bg-rose-600"
                          : "bg-blue-600"
                      }`}
                      style={{ width: `${widthPct}%` }}
                    />
                    {peerMarkerPct !== null && (
                      <div
                        title={`Peer Median: ${formatCurrency(row.peer_median)}`}
                        className="absolute top-0 bottom-0 w-0.5 bg-amber-600"
                        style={{ left: `${peerMarkerPct}%` }}
                      />
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        {/* Severity Family Chain */}
        <section className="clinical-card overflow-hidden rounded-2xl">
          <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3 dark:border-slate-800">
            <div className="flex items-center gap-2">
              <Layers className="h-4 w-4 text-blue-600 dark:text-blue-400" />
              <h2 className="text-sm font-semibold text-slate-900 dark:text-white">Severity-Family Ladder</h2>
            </div>
            {data && data.severity_chain.some((r) => r.is_inverted) && (
              <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-700 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-200">
                <AlertTriangle className="h-3 w-3" /> Inversions Flagged
              </span>
            )}
          </div>
          <div className="max-h-96 overflow-auto">
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 border-b border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400">
                <tr>
                  <th className="px-3 py-2 font-semibold">Hospital</th>
                  <th className="px-3 py-2 font-semibold">Payer</th>
                  <th className="px-3 py-2 font-semibold">DRG (Tier)</th>
                  <th className="px-3 py-2 text-right font-semibold">$/Case</th>
                  <th className="px-3 py-2 text-right font-semibold">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                {data?.severity_chain.slice(0, 80).map((r, i) => (
                  <tr
                    key={`${r.hospital_anon_id}-${r.ms_drg}-${r.payer_name}-${i}`}
                    className={
                      r.is_inverted
                        ? "bg-rose-50/50 dark:bg-rose-500/5"
                        : "hover:bg-slate-50 dark:hover:bg-slate-800/30"
                    }
                  >
                    <td className="px-3 py-2 font-mono text-slate-900 dark:text-slate-200">{r.hospital_anon_id}</td>
                    <td className="px-3 py-2 text-slate-700 dark:text-slate-300">{r.payer_name}</td>
                    <td className="px-3 py-2 font-mono text-slate-700 dark:text-slate-300">
                      DRG {r.ms_drg} ({r.severity_tier || "—"})
                    </td>
                    <td className="px-3 py-2 text-right font-semibold tabular-nums text-slate-900 dark:text-white">
                      {formatCurrency(r.normalized_dollars_per_case)}
                    </td>
                    <td className="px-3 py-2 text-right">
                      {r.is_inverted ? (
                        <span className="rounded border border-rose-200 bg-rose-50 px-1.5 py-0.5 text-[10px] font-semibold text-rose-700 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-300">
                          Inverted
                        </span>
                      ) : (
                        <span className="font-medium text-emerald-700 dark:text-emerald-400">OK</span>
                      )}
                    </td>
                  </tr>
                ))}
                {(!data || data.severity_chain.length === 0) && (
                  <tr>
                    <td colSpan={5} className="px-3 py-6 text-center text-slate-500">
                      No paired severity-family rows available.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>

        {/* 2026 Actual vs Contracted */}
        <section className="clinical-card overflow-hidden rounded-2xl">
          <div className="border-b border-slate-200 px-4 py-3 dark:border-slate-800">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              Actual Allowed (<TermTooltip term="2026 P10/Median/P90" />) vs. Contracted
            </h2>
          </div>
          <div className="max-h-96 overflow-auto">
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 border-b border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400">
                <tr>
                  <th className="px-3 py-2 font-semibold">Hospital / Payer</th>
                  <th className="px-3 py-2 text-right font-semibold">Contracted</th>
                  <th className="px-3 py-2 text-right font-semibold">2026 Median</th>
                  <th className="px-3 py-2 text-right font-semibold">P10 – P90</th>
                  <th className="px-3 py-2 text-right font-semibold">Claims</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                {data?.paid_vs_contracted.map((r, i) => (
                  <tr key={`${r.hospital_anon_id}-${r.payer_name}-${i}`}>
                    <td className="px-3 py-2">
                      <span className="font-mono text-slate-900 dark:text-slate-200">{r.hospital_anon_id}</span>{" "}
                      <span className="text-slate-500 dark:text-slate-400">{r.payer_name}</span>
                    </td>
                    <td className="px-3 py-2 text-right font-semibold tabular-nums text-slate-900 dark:text-white">
                      {formatCurrency(r.normalized_dollars_per_case)}
                    </td>
                    <td className="px-3 py-2 text-right font-semibold tabular-nums text-blue-600 dark:text-blue-400">
                      {formatCurrency(r.median_allowed_2026)}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums text-slate-600 dark:text-slate-300">
                      {formatCurrency(r.p10_allowed_2026)} – {formatCurrency(r.p90_allowed_2026)}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums text-slate-600 dark:text-slate-300">
                      {formatNumber(r.claim_count_2026)}
                    </td>
                  </tr>
                ))}
                {(!data || data.paid_vs_contracted.length === 0) && (
                  <tr>
                    <td colSpan={5} className="px-4 py-6 text-center text-slate-500">
                      Sampled hospital MRFs publish <code className="font-mono">count=0</code> or blank allowed quantiles
                      for DRG {drg}. Use What-If Sandbox or Live Inspector to simulate 2026 stop-loss gaps.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  );
}

export default function DrgExplorerPage() {
  return (
    <Suspense fallback={<TablePageSkeleton cards={6} rows={7} />}>
      <DrgExplorerContent />
    </Suspense>
  );
}

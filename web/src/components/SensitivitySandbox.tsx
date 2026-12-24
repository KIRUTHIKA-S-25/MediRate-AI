"use client";

import React, { useEffect, useMemo, useState, useTransition } from "react";
import { Sliders, ShieldAlert, CheckCircle2 } from "lucide-react";
import { TermTooltip } from "@/components/TermTooltip";
import { EmptyStateCard } from "@/components/UiPrimitives";
import { formatCurrency, formatPercent } from "@/lib/format";

export interface SandboxRow {
  benchmark_id: string;
  hospital_anon_id: string;
  state: string | null;
  wage_index: number | null;
  ccr: number | null;
  ms_drg: string;
  description: string | null;
  severity_family: string | null;
  severity_tier: string | null;
  gmlos: number | null;
  amlos: number | null;
  payer_name: string;
  plan_name: string | null;
  peer_group: string;
  conversion_method: string | null;
  raw_rate: number | null;
  conversion_multiplier: number | null;
  normalized_dollars_per_case: number;
  gross_charge: number | null;
  estimated_cost: number | null;
  medicare_benchmark: number | null;
  pct_of_medicare: number | null;
  wage_adj_dollars: number | null;
  peer_median: number | null;
  peer_robust_z: number | null;
  median_allowed_2026: number | null;
  p10_allowed_2026: number | null;
  p90_allowed_2026: number | null;
  claim_count_2026: number | null;
  anomaly_id: string | null;
  anomaly_type: string | null;
  severity_score: number | null;
  is_inverted?: boolean;
}

type LosPreset = "0.75x_gmlos" | "gmlos" | "amlos" | "1.25x_amlos";

function median(values: number[]): number {
  if (values.length === 0) return 0;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 !== 0 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

function simulateRow(
  row: SandboxRow,
  losPreset: LosPreset,
  ccrMultiplier: number,
  laborShare: number
): { simDollars: number; simWageAdj: number; simCost: number | null; simMarkup: number | null } {
  const gmlos = row.gmlos && row.gmlos > 0 ? row.gmlos : 4.0;
  const amlos = row.amlos && row.amlos > 0 ? row.amlos : gmlos * 1.25;
  let targetLos = gmlos;
  if (losPreset === "0.75x_gmlos") targetLos = gmlos * 0.75;
  else if (losPreset === "amlos") targetLos = amlos;
  else if (losPreset === "1.25x_amlos") targetLos = amlos * 1.25;

  let simDollars = row.normalized_dollars_per_case;
  if (row.conversion_method === "PER_DIEM_X_GMLOS") {
    const daily =
      row.raw_rate && row.raw_rate > 0
        ? row.raw_rate
        : row.conversion_multiplier && row.conversion_multiplier > 0
        ? row.normalized_dollars_per_case / row.conversion_multiplier
        : row.normalized_dollars_per_case / gmlos;
    simDollars = daily * targetLos;
  }

  const baseCcr = row.ccr && row.ccr > 0 ? row.ccr : null;
  const simCost =
    row.gross_charge && row.gross_charge > 0 && baseCcr
      ? row.gross_charge * (baseCcr * ccrMultiplier)
      : row.estimated_cost
      ? row.estimated_cost * ccrMultiplier
      : null;

  const wi = row.wage_index && row.wage_index > 0 ? row.wage_index : 1.0;
  const wiFactor = laborShare * wi + (1 - laborShare);
  const simWageAdj = simDollars / wiFactor;
  const simMarkup = simCost && simCost > 0 ? simDollars / simCost : null;

  return { simDollars, simWageAdj, simCost, simMarkup };
}

function evaluateScenarioFlags(
  rows: SandboxRow[],
  losPreset: LosPreset,
  ccrMultiplier: number,
  laborShare: number
) {
  const perRow = rows.map((row) => ({
    row,
    ...simulateRow(row, losPreset, ccrMultiplier, laborShare),
  }));

  const groupMap = new Map<string, number[]>();
  for (const item of perRow) {
    const key = `${item.row.peer_group}|${item.row.ms_drg}`;
    const arr = groupMap.get(key) ?? [];
    arr.push(item.simWageAdj);
    groupMap.set(key, arr);
  }

  const groupStats = new Map<string, { med: number; mad: number; count: number }>();
  for (const [key, vals] of groupMap.entries()) {
    const med = median(vals);
    const mad = median(vals.map((v) => Math.abs(v - med)));
    groupStats.set(key, { med, mad, count: vals.length });
  }

  return perRow.map((item) => {
    const key = `${item.row.peer_group}|${item.row.ms_drg}`;
    const stats = groupStats.get(key) ?? { med: item.simWageAdj, mad: 0, count: 1 };
    const scale = stats.mad > 0 ? stats.mad : Math.max(Math.abs(stats.med) * 0.05, 1);
    const simZ = item.simWageAdj === stats.med ? 0 : (0.6745 * (item.simWageAdj - stats.med)) / scale;
    const gap = Math.abs(item.simWageAdj - stats.med);
    const simFlagged =
      (stats.count >= 3 && Math.abs(simZ) > 3.5 && gap >= 3000) ||
      (item.row.anomaly_type !== null &&
        item.row.anomaly_type !== "PEER_RATE_OUTLIER_HIGH" &&
        item.row.anomaly_type !== "PEER_RATE_OUTLIER_LOW" &&
        item.row.anomaly_type !== "CHARGE_COST_DISCONNECT") ||
      (item.simMarkup !== null && item.simMarkup >= 2.5 && (item.row.pct_of_medicare ?? 0) >= 300);

    return {
      ...item,
      peerMedian: stats.med,
      simZ,
      simFlagged,
    };
  });
}

const EXTREME_GRID: Array<[LosPreset, number, number]> = [
  ["0.75x_gmlos", 0.8, 0.5],
  ["gmlos", 1.0, 0.676],
  ["amlos", 1.0, 0.676],
  ["1.25x_amlos", 1.2, 0.8],
  ["0.75x_gmlos", 1.2, 0.8],
  ["1.25x_amlos", 0.8, 0.5],
];

export function SensitivitySandbox({
  rows,
  initialDrg = "ALL",
}: {
  rows: SandboxRow[];
  initialDrg?: string;
}) {
  const [losPreset, setLosPreset] = useState<LosPreset>("gmlos");
  const [ccrPctDelta, setCcrPctDelta] = useState<number>(0);
  const [laborSharePct, setLaborSharePct] = useState<number>(67.6);
  const [selectedDrg, setSelectedDrg] = useState<string>(initialDrg);
  const [, startTransition] = useTransition();

  useEffect(() => {
    setSelectedDrg(initialDrg);
  }, [initialDrg]);

  useEffect(() => {
    if (typeof window !== "undefined" && window.location.pathname === "/sandbox") {
      const next = new URLSearchParams(window.location.search);
      if (selectedDrg && selectedDrg !== "ALL") next.set("drg", selectedDrg);
      else next.delete("drg");
      const qs = next.toString();
      const targetUrl = qs ? `/sandbox?${qs}` : "/sandbox";
      if (`${window.location.pathname}${window.location.search}` !== targetUrl) {
        window.history.replaceState(null, "", targetUrl);
      }
    }
  }, [selectedDrg]);

  const drgs = useMemo(
    () => Array.from(new Set(rows.map((r) => r.ms_drg))).sort(),
    [rows]
  );

  const filteredRows = useMemo(
    () => (selectedDrg === "ALL" ? rows : rows.filter((r) => r.ms_drg === selectedDrg)),
    [rows, selectedDrg]
  );

  const stabilityById = useMemo(() => {
    const counts = new Map<string, number>();
    for (const [lp, ccrM, ls] of EXTREME_GRID) {
      const evaluated = evaluateScenarioFlags(filteredRows, lp, ccrM, ls);
      for (const item of evaluated) {
        counts.set(item.row.benchmark_id, (counts.get(item.row.benchmark_id) ?? 0) + (item.simFlagged ? 1 : 0));
      }
    }
    return counts;
  }, [filteredRows]);

  const activeResults = useMemo(() => {
    const evaluated = evaluateScenarioFlags(
      filteredRows,
      losPreset,
      1 + ccrPctDelta / 100,
      laborSharePct / 100
    );
    return evaluated
      .map((item) => {
        const hitCount = stabilityById.get(item.row.benchmark_id) ?? 0;
        const stabilityPct = Math.round((hitCount / EXTREME_GRID.length) * 100);
        const status: "assumption_proof" | "assumption_sensitive" | "normal" =
          hitCount === EXTREME_GRID.length
            ? "assumption_proof"
            : hitCount > 0 || item.simFlagged || item.row.anomaly_id !== null
            ? "assumption_sensitive"
            : "normal";
        return { ...item, stabilityPct, status };
      })
      .sort((a, b) => Math.abs(b.simZ) - Math.abs(a.simZ));
  }, [filteredRows, losPreset, ccrPctDelta, laborSharePct, stabilityById]);

  const proofCount = activeResults.filter((r) => r.status === "assumption_proof").length;
  const sensitiveCount = activeResults.filter((r) => r.status === "assumption_sensitive").length;

  return (
    <section className="clinical-card space-y-4 rounded-2xl p-5">
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-200 pb-4 dark:border-slate-800">
        <div>
          <div className="flex items-center gap-2">
            <Sliders className="h-4 w-4 text-blue-600 dark:text-blue-400" />
            <h2 className="text-base font-bold text-slate-900 dark:text-white">
              {proofCount > 0
                ? `${proofCount} Assumption-Proof Leads Stay Flagged Even Under Extreme What-If Shifts`
                : "Normalization Sensitivity & Stability Stress Test"}
            </h2>
          </div>
          <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">
            Each row recalculates wage-adjusted peer <TermTooltip term="MAD Robust Z-Score" label="z-scores" /> live across LOS, CCR, and wage-share grid settings.
          </p>
        </div>

        <select
          aria-label="Filter sandbox sensitivity by MS-DRG"
          value={selectedDrg}
          onChange={(e) => setSelectedDrg(e.target.value)}
          className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
        >
          <option value="ALL">All Key MS-DRGs ({rows.length} rows)</option>
          {drgs.map((d) => (
            <option key={d} value={d}>
              DRG {d}
            </option>
          ))}
        </select>
      </div>

      {/* Controls */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="clinical-subcard rounded-xl p-3.5">
          <p className="text-xs font-semibold text-slate-700 dark:text-slate-300">
            1. Per-Diem <TermTooltip term="GMLOS" /> / <TermTooltip term="AMLOS" />
          </p>
          <div className="mt-2 grid grid-cols-2 gap-1.5 text-[11px]" role="group" aria-label="Per-diem LOS preset">
            {(
              [
                ["0.75x_gmlos", "0.75x GMLOS"],
                ["gmlos", "GMLOS (Base)"],
                ["amlos", "AMLOS"],
                ["1.25x_amlos", "1.25x AMLOS"],
              ] as const
            ).map(([val, label]) => (
              <button
                key={val}
                type="button"
                aria-pressed={losPreset === val}
                onClick={() => startTransition(() => setLosPreset(val))}
                className={`rounded-lg border px-2 py-1.5 font-medium transition-colors ${
                  losPreset === val
                    ? "border-blue-600 bg-blue-600 text-white shadow-xs"
                    : "border-slate-200 bg-white text-slate-700 hover:bg-slate-100 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300 dark:hover:text-white"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="clinical-subcard rounded-xl p-3.5">
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold text-slate-700 dark:text-slate-300">
              2. HCRIS <TermTooltip term="CCR" /> Adjustment
            </span>
            <span className="font-mono font-semibold text-blue-700 tabular-nums dark:text-blue-400">
              {ccrPctDelta > 0 ? `+${ccrPctDelta}%` : `${ccrPctDelta}%`}
            </span>
          </div>
          <input
            aria-label="HCRIS cost-to-charge ratio adjustment percentage"
            type="range"
            min={-20}
            max={20}
            step={5}
            value={ccrPctDelta}
            onChange={(e) => setCcrPctDelta(Number(e.target.value))}
            className="mt-3 w-full"
          />
          <div className="mt-1 flex justify-between text-[10px] text-slate-600 tabular-nums dark:text-slate-400">
            <span>-20%</span>
            <span>Baseline CCR</span>
            <span>+20%</span>
          </div>
        </div>

        <div className="clinical-subcard rounded-xl p-3.5">
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold text-slate-700 dark:text-slate-300">
              3. <TermTooltip term="Wage Index" /> Labor Share
            </span>
            <span className="font-mono font-semibold text-blue-700 tabular-nums dark:text-blue-400">
              {laborSharePct.toFixed(1)}%
            </span>
          </div>
          <input
            aria-label="CMS wage-index labor share percentage"
            type="range"
            min={50}
            max={80}
            step={0.4}
            value={laborSharePct}
            onChange={(e) => setLaborSharePct(Number(e.target.value))}
            className="mt-3 w-full"
          />
          <div className="mt-1 flex justify-between text-[10px] text-slate-600 tabular-nums dark:text-slate-400">
            <span>50%</span>
            <span>67.6% CMS</span>
            <span>80%</span>
          </div>
        </div>
      </div>

      {/* Stability KPI Strip */}
      <div className="flex flex-wrap items-center gap-3 text-xs">
        <span className="inline-flex items-center gap-1.5 rounded-full border border-rose-200 bg-rose-50 px-3 py-1 font-semibold text-rose-800 tabular-nums dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-200">
          <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
          Assumption-Proof Leads: {proofCount}
        </span>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-3 py-1 font-semibold text-amber-800 tabular-nums dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-200">
          Assumption-Sensitive: {sensitiveCount}
        </span>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 font-semibold text-emerald-800 tabular-nums dark:border-emerald-500/30 dark:bg-emerald-500/10 dark:text-emerald-200">
          <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
          Stable Normal Peers: {activeResults.length - proofCount - sensitiveCount}
        </span>
      </div>

      {/* Recalculated Table */}
      <div className="max-h-[58vh] overflow-auto rounded-xl border border-slate-200 dark:border-slate-800">
        <table className="w-full text-left text-xs">
          <thead className="sticky top-0 z-10 border-b border-slate-200 bg-slate-50/95 text-slate-700 backdrop-blur dark:border-slate-800 dark:bg-slate-900/95 dark:text-slate-300">
            <tr>
              <th className="px-3 py-2 font-semibold">Hospital</th>
              <th className="px-3 py-2 font-semibold">DRG</th>
              <th className="px-3 py-2 font-semibold">Payer / Method</th>
              <th className="px-3 py-2 text-right font-semibold">Simulated $/Case</th>
              <th className="px-3 py-2 text-right font-semibold">Wage-Adj $/Case</th>
              <th className="px-3 py-2 text-right font-semibold">Peer Median</th>
              <th className="px-3 py-2 text-center font-semibold">Risk Tier</th>
              <th className="px-3 py-2 text-right font-semibold">Stability Check</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
            {activeResults.slice(0, 15).map((item) => {
              const absZ = Math.abs(item.simZ);
              const riskTier = absZ >= 5 ? "High" : absZ >= 3.5 || item.simFlagged ? "Medium" : "Watch";
              const riskClass =
                riskTier === "High"
                  ? "border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-200"
                  : riskTier === "Medium"
                  ? "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-200"
                  : "border-slate-200 bg-slate-100 text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300";

              return (
                <tr key={item.row.benchmark_id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                  <td className="px-3 py-2 font-mono font-semibold text-slate-900 dark:text-white">
                    {item.row.hospital_anon_id}
                  </td>
                  <td className="px-3 py-2 font-mono font-semibold text-blue-700 dark:text-blue-400">
                    DRG {item.row.ms_drg}
                  </td>
                  <td className="px-3 py-2 text-slate-700 dark:text-slate-300">
                    {item.row.payer_name}{" "}
                    <span className="font-mono text-[10px] text-slate-600 dark:text-slate-400">
                      ({item.row.conversion_method})
                    </span>
                  </td>
                  <td className="px-3 py-2 text-right font-semibold tabular-nums text-slate-900 dark:text-white">
                    {formatCurrency(item.simDollars)}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-slate-700 dark:text-slate-200">
                    {formatCurrency(item.simWageAdj)}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-slate-600 dark:text-slate-300">
                    {formatCurrency(item.peerMedian)}
                  </td>
                  <td className="px-3 py-2 text-center whitespace-nowrap">
                    <span
                      title={`Simulated MAD Robust Z: ${item.simZ >= 0 ? "+" : ""}${item.simZ.toFixed(2)}`}
                      className={`inline-block rounded-full border px-2 py-0.5 text-[10px] font-semibold ${riskClass}`}
                    >
                      {riskTier}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-right whitespace-nowrap">
                    {item.status === "assumption_proof" ? (
                      <span
                        title={`Stability ${formatPercent(item.stabilityPct, 0)} across all LOS/CCR/Wage combinations`}
                        className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-[10px] font-semibold text-emerald-700 dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-300"
                      >
                        <CheckCircle2 className="h-3 w-3" /> Survives What-If
                      </span>
                    ) : item.status === "assumption_sensitive" ? (
                      <span
                        title={`Sensitivity stability ${formatPercent(item.stabilityPct, 0)} — shifts across LOS/CCR presets`}
                        className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-[10px] font-semibold text-amber-800 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-200"
                      >
                        <ShieldAlert className="h-3 w-3" /> LOS-Sensitive
                      </span>
                    ) : (
                      <span className="text-[11px] font-medium text-emerald-700 dark:text-emerald-400">
                        Within Peer Norm
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
            {activeResults.length === 0 && (
              <tr>
                <td colSpan={8} className="p-6">
                  <EmptyStateCard
                    title="No rows for this MS-DRG selection"
                    description="Reset to All Key MS-DRGs or default GMLOS assumptions."
                    onReset={() => {
                      setSelectedDrg("ALL");
                      setLosPreset("gmlos");
                      setCcrPctDelta(0);
                      setLaborSharePct(67.6);
                    }}
                  />
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}

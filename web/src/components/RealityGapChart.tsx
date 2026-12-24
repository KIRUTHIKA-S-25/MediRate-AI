"use client";

import React, { useMemo, useState } from "react";
import { Radar } from "lucide-react";
import { RateHoverCard, type RateHoverDetails } from "@/components/RateHoverCard";
import { TermTooltip } from "@/components/TermTooltip";
import { EmptyStateCard } from "@/components/UiPrimitives";
import { formatCurrency, formatNumber } from "@/lib/format";
import type { SandboxRow } from "@/components/SensitivitySandbox";

type Quadrant = "all" | "under_realized" | "stop_loss_spike" | "ghost_low_volume";
type PointQuadrant = Exclude<Quadrant, "all"> | "aligned";

function classifyQuadrant(row: SandboxRow): PointQuadrant {
  const claims = row.claim_count_2026 ?? 0;
  const contracted = row.normalized_dollars_per_case;
  const med = row.median_allowed_2026;
  const p90 = row.p90_allowed_2026;

  if (claims <= 10 && ((row.pct_of_medicare ?? 0) >= 300 || (row.peer_robust_z ?? 0) > 3.5 || contracted >= 75_000)) {
    return "ghost_low_volume";
  }
  if (med !== null && med > 0 && med < contracted * 0.7) {
    return "under_realized";
  }
  if (p90 !== null && p90 > contracted * 1.35) {
    return "stop_loss_spike";
  }
  return "aligned";
}

export const RealityGapChart = React.memo(function RealityGapChart({ rows }: { rows: SandboxRow[] }) {
  const [quadrant, setQuadrant] = useState<Quadrant>("all");
  const [hoveredRow, setHoveredRow] = useState<(SandboxRow & { quadrant: PointQuadrant }) | null>(null);

  const points = useMemo(() => {
    return rows
      .filter((r) => r.median_allowed_2026 !== null || (r.claim_count_2026 ?? 0) <= 10)
      .map((r) => ({
        ...r,
        quadrant: classifyQuadrant(r),
      }));
  }, [rows]);

  const counts = useMemo(() => {
    const c = { under_realized: 0, stop_loss_spike: 0, ghost_low_volume: 0, aligned: 0 };
    for (const p of points) {
      c[p.quadrant] += 1;
    }
    return c;
  }, [points]);

  const filtered = useMemo(
    () => (quadrant === "all" ? points : points.filter((p) => p.quadrant === quadrant)),
    [points, quadrant]
  );

  const plotPoints = filtered.filter((p) => p.median_allowed_2026 !== null);
  const maxAxis = Math.max(
    50_000,
    ...plotPoints.map((p) => Math.max(p.normalized_dollars_per_case, p.p90_allowed_2026 ?? p.median_allowed_2026 ?? 0))
  );

  const width = 620;
  const height = 290;
  const pad = 56;
  const innerW = width - pad * 2;
  const innerH = height - pad * 2;
  const sx = (v: number) => pad + (v / maxAxis) * innerW;
  const sy = (v: number) => pad + innerH - (v / maxAxis) * innerH;

  const radarHeadline =
    counts.stop_loss_spike > 0 || counts.under_realized > 0
      ? `2026 Claims vs. Contracts: ${counts.stop_loss_spike} Stop-Loss Spikes & ${counts.under_realized} Under-Realized`
      : `${formatNumber(counts.ghost_low_volume)} Extreme Contracted Rates Have ≤10 Reported 2026 Claims`;

  const hoverDetail: RateHoverDetails | null = hoveredRow
    ? {
        hospitalAnonId: hoveredRow.hospital_anon_id,
        peerGroup: hoveredRow.peer_group,
        state: hoveredRow.state,
        payerName: `${hoveredRow.payer_name} (DRG ${hoveredRow.ms_drg})`,
        normalizedDollars: hoveredRow.normalized_dollars_per_case,
        conversionMethod: hoveredRow.conversion_method,
        rawRate: hoveredRow.raw_rate,
        conversionMultiplier: hoveredRow.conversion_multiplier,
        pctOfMedicare: hoveredRow.pct_of_medicare,
        isOutlier: hoveredRow.quadrant !== "aligned",
        outlierReason:
          hoveredRow.quadrant === "stop_loss_spike"
            ? "Stop-Loss Spike"
            : hoveredRow.quadrant === "under_realized"
            ? "Under-Realized Contract"
            : "Ghost / Low-Volume Rate",
      }
    : null;

  return (
    <section className="clinical-card space-y-4 rounded-2xl p-5">
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-200 pb-4 dark:border-slate-800">
        <div>
          <div className="flex items-center gap-2">
            <Radar className="h-4 w-4 text-blue-600 dark:text-blue-400" />
            <h2 className="text-base font-bold text-slate-900 dark:text-white">{radarHeadline}</h2>
          </div>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Each point compares contracted $/case against MRF actual allowed claims (<TermTooltip term="2026 P10/Median/P90" />
            ). Hover table rows or chart points to inspect conversion math.
          </p>
        </div>

        <div className="flex flex-wrap gap-1.5 text-xs" role="group" aria-label="Filter 2026 reality quadrants">
          {(
            [
              ["all", `All (${points.length})`],
              ["under_realized", `Under-Realized (${counts.under_realized})`],
              ["stop_loss_spike", `Stop-Loss Spikes (${counts.stop_loss_spike})`],
              ["ghost_low_volume", `Ghost / Low-Vol (${counts.ghost_low_volume})`],
            ] as const
          ).map(([q, label]) => (
            <button
              key={q}
              type="button"
              aria-pressed={quadrant === q}
              onClick={() => setQuadrant(q)}
              className={`rounded-lg border px-2.5 py-1 font-medium tabular-nums transition-colors ${
                quadrant === q
                  ? "border-blue-600 bg-blue-600 text-white shadow-xs"
                  : "border-slate-200 bg-slate-50 text-slate-700 hover:text-slate-900 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300 dark:hover:text-white"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="clinical-subcard rounded-xl p-4 lg:col-span-6">
          {plotPoints.length === 0 ? (
            <EmptyStateCard
              title="No 2026 allowed-amount claim points in this quadrant"
              description="Most sampled files publish zeroed 2026 claim counts (count=0). Hover rows on the right or switch quadrants to inspect Ghost / Low-Vol contracts."
              onReset={quadrant !== "all" ? () => setQuadrant("all") : undefined}
              resetLabel="Show All Quadrants"
            />
          ) : (
            <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-auto">
              {[0.25, 0.5, 0.75, 1].map((frac) => (
                <g key={frac}>
                  <line
                    x1={pad}
                    y1={sy(frac * maxAxis)}
                    x2={width - pad}
                    y2={sy(frac * maxAxis)}
                    className="stroke-slate-200 dark:stroke-slate-800"
                  />
                  <line
                    x1={sx(frac * maxAxis)}
                    y1={pad}
                    x2={sx(frac * maxAxis)}
                    y2={height - pad}
                    className="stroke-slate-200 dark:stroke-slate-800"
                  />
                </g>
              ))}
              {/* Annotated Reference Parity & Anomaly Threshold Lines */}
              <g>
                <line
                  x1={sx(0)}
                  y1={sy(0)}
                  x2={sx(maxAxis)}
                  y2={sy(maxAxis)}
                  stroke="#059669"
                  strokeDasharray="4 4"
                />
                <text x={sx(maxAxis * 0.72)} y={sy(maxAxis * 0.75)} fill="#059669" fontSize="9.5" fontWeight="600">
                  Contract = Paid Parity
                </text>
              </g>
              <g>
                <line
                  x1={sx(0)}
                  y1={sy(0)}
                  x2={sx(maxAxis / 1.35)}
                  y2={sy(maxAxis)}
                  stroke="#E11D48"
                  strokeDasharray="2 3"
                  strokeWidth={1.2}
                />
                <text x={sx(maxAxis * 0.52)} y={pad + 12} fill="#E11D48" fontSize="9.5" fontWeight="600">
                  Stop-Loss Anomaly Threshold
                </text>
              </g>

              <line x1={pad} y1={pad} x2={pad} y2={height - pad} className="stroke-slate-300 dark:stroke-slate-700" />
              <line
                x1={pad}
                y1={height - pad}
                x2={width - pad}
                y2={height - pad}
                className="stroke-slate-300 dark:stroke-slate-700"
              />

              <text x={width / 2} y={height - 12} textAnchor="middle" className="fill-slate-500 dark:fill-slate-400" fontSize="11">
                Contracted $/Case (Max {formatCurrency(maxAxis)})
              </text>
              <text
                x={14}
                y={height / 2}
                textAnchor="middle"
                className="fill-slate-500 dark:fill-slate-400"
                fontSize="11"
                transform={`rotate(-90 14 ${height / 2})`}
              >
                2026 Actual Allowed (P10–Med–P90)
              </text>

              {plotPoints.map((pt) => {
                const cx = sx(pt.normalized_dollars_per_case);
                const cy = sy(pt.median_allowed_2026 ?? 0);
                const yLow = sy(pt.p10_allowed_2026 ?? pt.median_allowed_2026 ?? 0);
                const yHigh = sy(pt.p90_allowed_2026 ?? pt.median_allowed_2026 ?? 0);
                const radius = Math.min(10, Math.max(4, Math.sqrt(pt.claim_count_2026 ?? 4) * 1.1));
                const color =
                  pt.quadrant === "under_realized"
                    ? "#D97706"
                    : pt.quadrant === "stop_loss_spike"
                    ? "#E11D48"
                    : pt.quadrant === "ghost_low_volume"
                    ? "#64748B"
                    : "#059669";

                return (
                  <g
                    key={pt.benchmark_id}
                    className="cursor-pointer"
                    onMouseEnter={() => setHoveredRow(pt)}
                    onMouseLeave={() => setHoveredRow(null)}
                  >
                    <line x1={cx} y1={yLow} x2={cx} y2={yHigh} stroke={color} strokeWidth={1.5} strokeOpacity={0.65} />
                    <circle cx={cx} cy={cy} r={radius} fill={color} fillOpacity={0.85} />
                  </g>
                );
              })}
            </svg>
          )}
          <RateHoverCard detail={hoverDetail} emptyHint="Hover any plotted bubble or table row to inspect its conversion formula and Medicare multiple." />
        </div>

        <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800 lg:col-span-6">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-800 dark:bg-slate-900/70 dark:text-slate-400">
              <tr>
                <th className="px-3 py-2 font-semibold">Hospital / DRG</th>
                <th className="px-3 py-2 text-right font-semibold">Contracted</th>
                <th className="px-3 py-2 text-right font-semibold">2026 Med</th>
                <th className="px-3 py-2 text-right font-semibold">P90</th>
                <th className="px-3 py-2 text-right font-semibold">Claims</th>
                <th className="px-3 py-2 text-right font-semibold">Quadrant</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
              {filtered.slice(0, 12).map((pt) => (
                <tr
                  key={pt.benchmark_id}
                  onMouseEnter={() => setHoveredRow(pt)}
                  onMouseLeave={() => setHoveredRow(null)}
                  className="hover:bg-blue-50/40 dark:hover:bg-slate-800/40"
                >
                  <td className="px-3 py-2">
                    <span className="font-mono font-semibold text-slate-900 dark:text-white">
                      {pt.hospital_anon_id}
                    </span>{" "}
                    <span className="font-mono font-semibold text-blue-600 dark:text-blue-400">DRG {pt.ms_drg}</span>{" "}
                    <span className="text-slate-500 dark:text-slate-400">{pt.payer_name}</span>
                  </td>
                  <td className="px-3 py-2 text-right font-semibold tabular-nums text-slate-900 dark:text-white">
                    {formatCurrency(pt.normalized_dollars_per_case)}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-blue-600 dark:text-blue-400">
                    {formatCurrency(pt.median_allowed_2026)}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-slate-600 dark:text-slate-300">
                    {formatCurrency(pt.p90_allowed_2026)}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-slate-600 dark:text-slate-300">
                    {formatNumber(pt.claim_count_2026)}
                  </td>
                  <td className="px-3 py-2 text-right text-[10px] whitespace-nowrap">
                    {pt.quadrant === "under_realized" ? (
                      <span className="inline-block rounded-md border border-amber-200 bg-amber-50 px-1.5 py-0.5 font-semibold text-amber-800 whitespace-nowrap dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-200">
                        Under-Realized
                      </span>
                    ) : pt.quadrant === "stop_loss_spike" ? (
                      <span className="inline-block rounded-md border border-rose-200 bg-rose-50 px-1.5 py-0.5 font-semibold text-rose-700 whitespace-nowrap dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-200">
                        Stop-Loss Spike
                      </span>
                    ) : pt.quadrant === "ghost_low_volume" ? (
                      <span className="inline-block rounded-md border border-slate-200 bg-slate-100 px-1.5 py-0.5 font-semibold text-slate-700 whitespace-nowrap dark:border-slate-600 dark:bg-slate-800 dark:text-slate-300">
                        Ghost / Low-Vol
                      </span>
                    ) : (
                      <span className="font-medium text-emerald-700 dark:text-emerald-400">Aligned</span>
                    )}
                  </td>
                </tr>
              ))}
              {filtered.length === 0 && (
                <tr>
                  <td colSpan={6} className="p-6">
                    <EmptyStateCard
                      title="No records in this quadrant"
                      description="No benchmark contracts matched this 2026 quadrant filter."
                      onReset={() => setQuadrant("all")}
                      resetLabel="Show All Quadrants"
                    />
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
});

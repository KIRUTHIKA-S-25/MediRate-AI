"use client";

import React, { useMemo, useState } from "react";
import { GitCompareArrows } from "lucide-react";
import { RateHoverCard, type RateHoverDetails } from "@/components/RateHoverCard";
import { formatCurrency } from "@/lib/format";
import type { SandboxRow } from "@/components/SensitivitySandbox";

const FAMILIES: ReadonlyArray<{ id: string; label: string; short: string; codes: string[] }> = [
  { id: "190-192", label: "COPD: 190 vs 191 vs 192", short: "COPD (190–192)", codes: ["192", "191", "190"] },
  { id: "871-872", label: "Sepsis: 871 vs 872", short: "Sepsis (871–872)", codes: ["872", "871"] },
  { id: "291-293", label: "Heart Failure: 291 vs 292 vs 293", short: "Heart Failure (291–293)", codes: ["293", "292", "291"] },
  { id: "064-066", label: "Stroke: 064 vs 065 vs 066", short: "Stroke (064–066)", codes: ["066", "065", "064"] },
  { id: "469-470", label: "Joint Replacement: 469 vs 470", short: "Joint Replacement (469–470)", codes: ["470", "469"] },
];

export const SeverityChainChart = React.memo(function SeverityChainChart({ rows }: { rows: SandboxRow[] }) {
  const [familyId, setFamilyId] = useState<string>("190-192");
  const [hoveredKey, setHoveredKey] = useState<string | null>(null);
  const [hoveredPoint, setHoveredPoint] = useState<SandboxRow | null>(null);
  const activeFamily = FAMILIES.find((f) => f.id === familyId) ?? FAMILIES[0];

  const { series, spreadBars, maxRate, invertedCount, medicareRef, peerRef } = useMemo(() => {
    const codeSet = new Set<string>(activeFamily.codes);
    const famRows = rows.filter(
      (r) => codeSet.has(r.ms_drg) || r.severity_family === activeFamily.id
    );

    const byChain = new Map<
      string,
      {
        hospital: string;
        payer: string;
        points: Map<string, SandboxRow>;
        inverted: boolean;
      }
    >();

    for (const r of famRows) {
      const key = `${r.hospital_anon_id}|${r.payer_name}`;
      const entry = byChain.get(key) ?? {
        hospital: r.hospital_anon_id,
        payer: r.payer_name,
        points: new Map<string, SandboxRow>(),
        inverted: false,
      };
      entry.points.set(r.ms_drg, r);
      if (r.is_inverted) entry.inverted = true;
      byChain.set(key, entry);
    }

    const chainList = Array.from(byChain.values()).map((c) => {
      const orderedVals = activeFamily.codes.flatMap((code) => {
        const row = c.points.get(code);
        return row !== undefined ? [{ code, val: row.normalized_dollars_per_case, row }] : [];
      });
      let hasInversion = c.inverted;
      for (let i = 1; i < orderedVals.length; i++) {
        if (orderedVals[i].val < orderedVals[i - 1].val) {
          hasInversion = true;
        }
      }
      return { ...c, orderedVals, hasInversion };
    });

    const byHospDrg = new Map<string, number[]>();
    for (const r of famRows) {
      const k = `${r.hospital_anon_id}|${r.ms_drg}`;
      const arr = byHospDrg.get(k) ?? [];
      arr.push(r.normalized_dollars_per_case);
      byHospDrg.set(k, arr);
    }

    const spreads = Array.from(byHospDrg.entries())
      .filter(([, vals]) => vals.length >= 2)
      .map(([k, vals]) => {
        const [hospital, drg] = k.split("|");
        const minV = Math.min(...vals);
        const maxV = Math.max(...vals);
        return {
          hospital,
          drg,
          minV,
          maxV,
          ratio: minV > 0 ? maxV / minV : 1,
        };
      })
      .sort((a, b) => b.ratio - a.ratio);

    const allVals = famRows.map((r) => r.normalized_dollars_per_case);
    const highestCode = activeFamily.codes[activeFamily.codes.length - 1];
    const highestSample = famRows.find((r) => r.ms_drg === highestCode);
    return {
      series: chainList,
      spreadBars: spreads,
      maxRate: Math.max(10_000, ...allVals),
      invertedCount: chainList.filter((c) => c.hasInversion).length,
      medicareRef: highestSample?.medicare_benchmark ?? null,
      peerRef: highestSample?.peer_median ?? null,
    };
  }, [rows, activeFamily]);

  const width = 620;
  const height = 270;
  const padX = 68;
  const padY = 30;
  const plotW = width - padX * 2;
  const plotH = height - padY * 2;

  const xForIndex = (idx: number, total: number) =>
    total <= 1 ? padX + plotW / 2 : padX + (idx / (total - 1)) * plotW;
  const yForValue = (val: number) => padY + plotH - (val / maxRate) * plotH;

  const maxSpread = spreadBars[0]?.ratio ?? 0;
  const dynamicHeadline =
    invertedCount > 0
      ? `${activeFamily.short}: ${invertedCount} payer contracts invert higher-severity MCC below milder tiers`
      : maxSpread > 1
      ? `${activeFamily.short}: 0 severity inversions; cross-payer spread reaches ${maxSpread.toFixed(1)}×`
      : `${activeFamily.short}: severity tier comparison across hospital contracts`;

  const hoverDetail: RateHoverDetails | null = hoveredPoint
    ? {
        hospitalAnonId: hoveredPoint.hospital_anon_id,
        peerGroup: hoveredPoint.peer_group,
        state: hoveredPoint.state,
        payerName: hoveredPoint.payer_name,
        normalizedDollars: hoveredPoint.normalized_dollars_per_case,
        conversionMethod: hoveredPoint.conversion_method,
        rawRate: hoveredPoint.raw_rate,
        conversionMultiplier: hoveredPoint.conversion_multiplier,
        pctOfMedicare: hoveredPoint.pct_of_medicare,
        isOutlier: Boolean(hoveredPoint.is_inverted || Math.abs(hoveredPoint.peer_robust_z ?? 0) > 3.5),
        outlierReason: hoveredPoint.is_inverted ? "Severity Inversion" : "Flagged Outlier",
      }
    : null;

  return (
    <section className="clinical-card space-y-4 rounded-2xl p-5">
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-200 pb-4 dark:border-slate-800">
        <div>
          <div className="flex items-center gap-2">
            <GitCompareArrows className="h-4 w-4 text-blue-600 dark:text-blue-400" />
            <h2 className="text-base font-bold text-slate-900 dark:text-white">{dynamicHeadline}</h2>
          </div>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Each connected line tracks one hospital-payer contract from mildest tier (left) to sickest MCC tier (right);
            downward rose slopes expose clinical severity inversions.
          </p>
        </div>

        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Select MS-DRG clinical severity family">
          {FAMILIES.map((fam) => (
            <button
              key={fam.id}
              type="button"
              aria-pressed={familyId === fam.id}
              onClick={() => setFamilyId(fam.id)}
              className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors ${
                familyId === fam.id
                  ? "border-blue-600 bg-blue-600 text-white shadow-xs"
                  : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300 dark:hover:text-white"
              }`}
            >
              {fam.label}
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="clinical-subcard rounded-xl p-4 lg:col-span-7">
          {series.length === 0 ? (
            <p className="py-12 text-center text-xs text-slate-500">
              No commercial rates loaded for {activeFamily.label}.
            </p>
          ) : (
            <>
              <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-auto">
                {[0, 0.25, 0.5, 0.75, 1].map((frac) => {
                  const gy = yForValue(frac * maxRate);
                  return (
                    <g key={frac}>
                      <line
                        x1={padX}
                        y1={gy}
                        x2={width - padX}
                        y2={gy}
                        className="stroke-slate-200 dark:stroke-slate-800"
                      />
                      <text
                        x={padX - 8}
                        y={gy + 3}
                        textAnchor="end"
                        className="fill-slate-500 dark:fill-slate-400"
                        fontSize="10"
                      >
                        {formatCurrency(frac * maxRate)}
                      </text>
                    </g>
                  );
                })}

                {/* Labeled Reference Lines for Top Severity Tier */}
                {medicareRef && medicareRef < maxRate && (
                  <g>
                    <line
                      x1={padX}
                      y1={yForValue(medicareRef)}
                      x2={width - padX}
                      y2={yForValue(medicareRef)}
                      stroke="#059669"
                      strokeDasharray="4 3"
                      strokeWidth={1.25}
                    />
                    <text
                      x={width - padX}
                      y={yForValue(medicareRef) - 4}
                      textAnchor="end"
                      fill="#059669"
                      fontSize="9"
                      fontWeight="600"
                    >
                      Medicare Expected
                    </text>
                  </g>
                )}
                {peerRef && peerRef < maxRate && (
                  <g>
                    <line
                      x1={padX}
                      y1={yForValue(peerRef)}
                      x2={width - padX}
                      y2={yForValue(peerRef)}
                      stroke="#D97706"
                      strokeDasharray="4 3"
                      strokeWidth={1.25}
                    />
                    <text
                      x={padX + 4}
                      y={yForValue(peerRef) - 4}
                      textAnchor="start"
                      fill="#D97706"
                      fontSize="9"
                      fontWeight="600"
                    >
                      Peer Median
                    </text>
                  </g>
                )}

                {activeFamily.codes.map((code, idx) => {
                  const x = xForIndex(idx, activeFamily.codes.length);
                  return (
                    <g key={code}>
                      <line
                        x1={x}
                        y1={padY}
                        x2={x}
                        y2={height - padY}
                        className="stroke-slate-300 dark:stroke-slate-700"
                        strokeDasharray="3 3"
                      />
                      <text
                        x={x}
                        y={height - 8}
                        textAnchor="middle"
                        className="fill-slate-700 dark:fill-slate-300"
                        fontSize="11"
                        fontFamily="monospace"
                      >
                        DRG {code}
                      </text>
                    </g>
                  );
                })}

                {series.map((s) => {
                  const seriesKey = `${s.hospital}-${s.payer}`;
                  const isHovered = hoveredKey === seriesKey;
                  const dimmed = hoveredKey !== null && !isHovered;
                  const coords = activeFamily.codes.flatMap((code, idx) => {
                    const row = s.points.get(code);
                    if (row === undefined) return [];
                    const val = row.normalized_dollars_per_case;
                    return [{ code, val, row, x: xForIndex(idx, activeFamily.codes.length), y: yForValue(val) }];
                  });

                  const strokeColor = s.hasInversion ? "#E11D48" : "#2563EB";
                  return (
                    <g
                      key={seriesKey}
                      className="cursor-pointer"
                      onMouseEnter={() => {
                        setHoveredKey(seriesKey);
                        if (coords.length > 0) setHoveredPoint(coords[coords.length - 1].row);
                      }}
                      onMouseLeave={() => {
                        setHoveredKey(null);
                        setHoveredPoint(null);
                      }}
                    >
                      {coords.length >= 2 &&
                        coords.slice(1).map((pt, i) => {
                          const prev = coords[i];
                          const edgeInverted = pt.val < prev.val;
                          return (
                            <line
                              key={`${prev.code}-${pt.code}`}
                              x1={prev.x}
                              y1={prev.y}
                              x2={pt.x}
                              y2={pt.y}
                              stroke={edgeInverted ? "#E11D48" : strokeColor}
                              strokeWidth={isHovered ? 3.5 : edgeInverted ? 2.75 : 1.5}
                              strokeOpacity={dimmed ? 0.15 : isHovered || edgeInverted ? 0.98 : 0.45}
                            />
                          );
                        })}
                      {coords.map((pt) => (
                        <circle
                          key={pt.code}
                          cx={pt.x}
                          cy={pt.y}
                          r={isHovered ? 5.5 : s.hasInversion ? 4.5 : 3.5}
                          fill={s.hasInversion ? "#E11D48" : "#2563EB"}
                          fillOpacity={dimmed ? 0.2 : 1}
                          onMouseEnter={() => setHoveredPoint(pt.row)}
                        />
                      ))}
                    </g>
                  );
                })}
              </svg>

              <RateHoverCard
                detail={hoverDetail}
                emptyHint="Hover any slope line or severity node to inspect hospital contract math and inversion status."
              />
            </>
          )}
        </div>

        {/* Cross-Payer Spread Ratio Bars */}
        <div className="clinical-subcard space-y-3 rounded-xl p-4 lg:col-span-5">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-700 dark:text-slate-300">
              Payer Spread Ratio (Max / Min Payer)
            </h3>
            <span className="text-[11px] text-slate-500">Same hospital &amp; DRG</span>
          </div>

          {spreadBars.length === 0 ? (
            <p className="py-8 text-center text-xs text-slate-500">
              Requires &ge;2 payers at the same hospital for {activeFamily.label}.
            </p>
          ) : (
            <div className="space-y-2.5">
              {spreadBars.slice(0, 8).map((sp) => {
                const barPct = Math.min(100, (sp.ratio / Math.max(3, spreadBars[0].ratio)) * 100);
                return (
                  <div key={`${sp.hospital}-${sp.drg}`} className="space-y-1 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-mono font-semibold text-slate-800 dark:text-slate-200">
                        {sp.hospital} &bull; DRG {sp.drg}
                      </span>
                      <span className="tabular-nums text-slate-600 dark:text-slate-300">
                        <strong
                          className={
                            sp.ratio >= 2.0 ? "text-rose-600 dark:text-rose-400" : "text-blue-600 dark:text-blue-400"
                          }
                        >
                          {sp.ratio.toFixed(2)}x
                        </strong>{" "}
                        ({formatCurrency(sp.minV)} – {formatCurrency(sp.maxV)})
                      </span>
                    </div>
                    <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                      <div
                        className={`h-full rounded-full ${sp.ratio >= 2.0 ? "bg-rose-600" : "bg-blue-600"}`}
                        style={{ width: `${barPct}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </section>
  );
});

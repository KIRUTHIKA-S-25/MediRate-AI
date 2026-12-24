"use client";

import React, { useState } from "react";
import Link from "next/link";
import { formatCurrency } from "@/lib/format";

export interface TopDrgChartItem {
  ms_drg: string;
  description: string;
  anomaly_count: number;
  median_commercial_rate: number | null;
  median_pct_of_medicare: number | null;
}

export function MedicarePctBarChart({ data }: { data: TopDrgChartItem[] }) {
  const [hovered, setHovered] = useState<string | null>(null);
  const items = data
    .filter((d) => d.median_pct_of_medicare !== null && d.median_pct_of_medicare > 0)
    .slice(0, 10);

  if (items.length === 0) {
    return (
      <div className="flex h-64 items-center justify-center text-xs text-slate-500">
        No Medicare % benchmark data available yet.
      </div>
    );
  }

  const maxVal = Math.max(200, ...items.map((d) => d.median_pct_of_medicare ?? 0));
  const yCeiling = Math.ceil(maxVal / 50) * 50;
  const ticks = [0, 100, Math.round(yCeiling * 0.5), yCeiling]
    .filter((v, i, arr) => arr.indexOf(v) === i)
    .sort((a, b) => a - b);

  const chartH = 210;
  const topPad = 18;
  const bottomPad = 34;
  const yFor = (val: number) => topPad + chartH - (val / yCeiling) * chartH;
  const line100Y = yFor(100);
  const activeItem = items.find((i) => i.ms_drg === hovered);

  return (
    <div className="relative">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600 dark:text-slate-300">
        <div className="flex items-center gap-4">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-sm bg-teal-600" /> Normal (&lt;180%)
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-sm bg-rose-500" /> Elevated (&ge;180%)
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-0.5 w-4 border-t-2 border-dashed border-[#0B1F3A] dark:border-slate-300" /> 100% Medicare
          </span>
        </div>
        {activeItem ? (
          <span className="font-semibold text-[#0B1F3A] tabular-nums dark:text-white">
            DRG {activeItem.ms_drg}: {activeItem.median_pct_of_medicare?.toFixed(1)}% MCR ·{" "}
            {formatCurrency(activeItem.median_commercial_rate)}
          </span>
        ) : (
          <span className="text-slate-400">Hover or click a bar to inspect</span>
        )}
      </div>

      <div className="w-full overflow-x-auto">
        <svg
          viewBox={`0 0 640 ${topPad + chartH + bottomPad}`}
          className="h-64 w-full min-w-[440px]"
          role="img"
          aria-label="Median percent of Medicare by Top MS-DRG"
        >
          {/* Horizontal Grid Lines */}
          {ticks.map((t) => {
            const y = yFor(t);
            const isBase = t === 100;
            return (
              <g key={t}>
                <line
                  x1={48}
                  x2={624}
                  y1={y}
                  y2={y}
                  className={isBase ? "stroke-[#0B1F3A] dark:stroke-slate-300" : "stroke-slate-200 dark:stroke-slate-800"}
                  strokeDasharray={isBase ? "5 4" : "3 3"}
                  strokeWidth={isBase ? 1.5 : 1}
                />
                <text
                  x={40}
                  y={y + 4}
                  textAnchor="end"
                  className="fill-slate-500 text-[10px] tabular-nums dark:fill-slate-400"
                >
                  {t}%
                </text>
              </g>
            );
          })}

          {/* Label on 100% Medicare line */}
          <text
            x={624}
            y={line100Y - 5}
            textAnchor="end"
            className="fill-[#0B1F3A] text-[9.5px] font-semibold dark:fill-slate-200"
          >
            100% Medicare Baseline
          </text>

          {/* Bars */}
          {items.map((item, idx) => {
            const slotW = (624 - 60) / items.length;
            const barW = Math.min(38, slotW * 0.62);
            const x = 60 + idx * slotW + (slotW - barW) / 2;
            const val = item.median_pct_of_medicare ?? 0;
            const y = yFor(val);
            const h = Math.max(4, topPad + chartH - y);
            const isElevated = val >= 180;
            const isActive = hovered === item.ms_drg;

            return (
              <Link key={item.ms_drg} href={`/drg-explorer?drg=${encodeURIComponent(item.ms_drg)}`}>
                <g
                  className="cursor-pointer"
                  onMouseEnter={() => setHovered(item.ms_drg)}
                  onMouseLeave={() => setHovered(null)}
                >
                  <rect
                    x={x}
                    y={y}
                    width={barW}
                    height={h}
                    rx={6}
                    ry={6}
                    className={
                      isElevated
                        ? isActive
                          ? "fill-rose-600 transition-colors"
                          : "fill-rose-500/90 transition-colors"
                        : isActive
                        ? "fill-teal-700 transition-colors"
                        : "fill-teal-600/90 transition-colors"
                    }
                  />
                  {isActive && (
                    <text
                      x={x + barW / 2}
                      y={Math.max(12, y - 5)}
                      textAnchor="middle"
                      className="fill-slate-900 text-[10px] font-bold tabular-nums dark:fill-white"
                    >
                      {val.toFixed(0)}%
                    </text>
                  )}
                  <text
                    x={x + barW / 2}
                    y={topPad + chartH + 18}
                    textAnchor="middle"
                    className="fill-slate-600 font-mono text-[10.5px] font-semibold dark:fill-slate-300"
                  >
                    {item.ms_drg}
                  </text>
                </g>
              </Link>
            );
          })}
        </svg>
      </div>
    </div>
  );
}

export function DrgRateBarChart({ data }: { data: TopDrgChartItem[] }) {
  const [hovered, setHovered] = useState<string | null>(null);
  const items = data
    .filter((d) => d.median_commercial_rate !== null && d.median_commercial_rate > 0)
    .slice(0, 7);

  if (items.length === 0) {
    return (
      <div className="flex h-56 items-center justify-center text-xs text-slate-500">
        No commercial DRG rates available.
      </div>
    );
  }

  const maxRate = Math.max(1, ...items.map((d) => d.median_commercial_rate ?? 0));

  return (
    <div className="space-y-3.5">
      {items.map((item) => {
        const rate = item.median_commercial_rate ?? 0;
        const pct = Math.max(6, (rate / maxRate) * 100);
        const isActive = hovered === item.ms_drg;
        return (
          <Link
            key={item.ms_drg}
            href={`/drg-explorer?drg=${encodeURIComponent(item.ms_drg)}`}
            onMouseEnter={() => setHovered(item.ms_drg)}
            onMouseLeave={() => setHovered(null)}
            className="group block space-y-1.5"
          >
            <div className="flex items-center justify-between gap-3 text-xs">
              <div className="flex min-w-0 items-center gap-2">
                <span className="shrink-0 rounded-md bg-[#0B1F3A]/8 px-1.5 py-0.5 font-mono text-[11px] font-bold text-[#0B1F3A] dark:bg-teal-500/15 dark:text-teal-300">
                  {item.ms_drg}
                </span>
                <span className="truncate font-medium text-slate-700 group-hover:text-teal-700 dark:text-slate-300 dark:group-hover:text-teal-300">
                  {item.description}
                </span>
              </div>
              <span className="shrink-0 font-bold tabular-nums text-[#0B1F3A] dark:text-white">
                {formatCurrency(rate)}
              </span>
            </div>
            <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
              <div
                className={`h-full rounded-full transition-all duration-300 ${
                  isActive
                    ? "bg-gradient-to-r from-teal-500 to-cyan-500"
                    : "bg-gradient-to-r from-[#0B1F3A] to-teal-600"
                }`}
                style={{ width: `${pct}%` }}
              />
            </div>
          </Link>
        );
      })}
    </div>
  );
}

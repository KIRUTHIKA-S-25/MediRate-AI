"use client";

import React from "react";
import { AlertTriangle, CheckCircle2 } from "lucide-react";
import { formatConversionMath, formatCurrency, formatPercent } from "@/lib/format";

export interface RateHoverDetails {
  hospitalAnonId: string;
  peerGroup?: string | null;
  state?: string | null;
  payerName: string;
  normalizedDollars: number;
  conversionMethod?: string | null;
  rawRate?: number | null;
  conversionMultiplier?: number | null;
  pctOfMedicare?: number | null;
  isOutlier: boolean;
  outlierReason?: string;
}

export function RateHoverCard({
  detail,
  emptyHint = "Hover any data point or line to inspect normalized $/case, conversion math, and peer status.",
}: {
  detail: RateHoverDetails | null;
  emptyHint?: string;
}) {
  if (!detail) {
    return (
      <div className="mt-2.5 flex min-h-[3.25rem] items-center rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs text-slate-500 dark:border-slate-800 dark:bg-slate-900/70 dark:text-slate-400">
        {emptyHint}
      </div>
    );
  }

  const mathText = formatConversionMath(
    detail.conversionMethod,
    detail.normalizedDollars,
    detail.rawRate,
    detail.conversionMultiplier
  );

  return (
    <div className="mt-2.5 rounded-xl border border-blue-200 bg-white px-3.5 py-2.5 text-xs shadow-xs dark:border-blue-500/30 dark:bg-slate-900">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="font-mono font-bold text-slate-900 dark:text-white">{detail.hospitalAnonId}</span>
          {(detail.peerGroup || detail.state) && (
            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600 dark:bg-slate-800 dark:text-slate-300">
              {detail.peerGroup || detail.state}
            </span>
          )}
          <span className="text-slate-400">&bull;</span>
          <span className="font-medium text-blue-600 dark:text-blue-400">{detail.payerName}</span>
        </div>

        <span
          className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
            detail.isOutlier
              ? "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-300"
              : "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-500/30 dark:bg-emerald-500/15 dark:text-emerald-300"
          }`}
        >
          {detail.isOutlier ? <AlertTriangle className="h-3 w-3" /> : <CheckCircle2 className="h-3 w-3" />}
          {detail.isOutlier ? detail.outlierReason || "Flagged Outlier" : "Within Peer Norm"}
        </span>
      </div>

      <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-slate-600 dark:text-slate-300">
        <span>
          Normalized:{" "}
          <strong className="font-semibold text-slate-900 tabular-nums dark:text-white">
            {formatCurrency(detail.normalizedDollars)}
          </strong>
        </span>
        <span>
          Method &amp; Math:{" "}
          <strong className="font-mono font-medium text-slate-800 dark:text-slate-200">
            {detail.conversionMethod || "CASE_RATE"} ({mathText})
          </strong>
        </span>
        <span>
          Medicare Multiple:{" "}
          <strong className="font-semibold text-slate-900 tabular-nums dark:text-white">
            {formatPercent(detail.pctOfMedicare)}
          </strong>
        </span>
      </div>
    </div>
  );
}

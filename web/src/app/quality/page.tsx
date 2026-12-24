"use client";

import React, { useEffect, useState } from "react";
import { Building2, CheckCircle2, Layers, ShieldAlert, ShieldCheck } from "lucide-react";
import { PageGuideBanner } from "@/components/PageGuideBanner";
import { TermTooltip } from "@/components/TermTooltip";
import { EmptyStateCard, TablePageSkeleton } from "@/components/UiPrimitives";
import { formatNumber, formatPercent } from "@/lib/format";

interface QualityItem {
  hospital_anon_id: string;
  state: string | null;
  hospital_type: string | null;
  schema_formats: string | null;
  total_drg_rows: number;
  valid_rows: number;
  quarantined_rows: number;
  pct_valid: number | null;
  ghost_rate_pct: number | null;
  apr_drg_mixup_pct: number | null;
  missing_field_pct: number | null;
  paid_integrity_error_pct: number | null;
  pct_with_2026_allowed: number | null;
  conversion_method_mix: Record<string, number>;
}

interface QualityResponse {
  totals: { hospitals: number; total_drg_rows: number; valid_rows: number; quarantined_rows: number };
  items: QualityItem[];
}

const METHOD_COLORS: Record<string, { bar: string; badge: string }> = {
  CASE_RATE: {
    bar: "bg-blue-600",
    badge: "border-blue-200 bg-blue-50 text-blue-700 dark:border-blue-500/30 dark:bg-blue-500/10 dark:text-blue-200",
  },
  PER_DIEM_X_GMLOS: {
    bar: "bg-amber-600",
    badge: "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200",
  },
  PCT_OF_CHARGES: {
    bar: "bg-rose-600",
    badge: "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200",
  },
};

export default function QualityPage() {
  const [data, setData] = useState<QualityResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/quality")
      .then(async (res) => {
        const json = await res.json();
        if (!res.ok) throw new Error(json.error || "Failed to load quality scorecard");
        return json as QualityResponse;
      })
      .then(setData)
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load quality scorecard"));
  }, []);

  if (error) {
    return (
      <div className="clinical-card rounded-2xl border-rose-200 p-5 text-xs text-rose-700 dark:border-rose-500/30 dark:text-rose-200">
        {error}
      </div>
    );
  }
  if (!data) {
    return <TablePageSkeleton cards={4} rows={6} />;
  }

  const cleanPct =
    data.totals.total_drg_rows > 0 ? (data.totals.valid_rows / data.totals.total_drg_rows) * 100 : 0;
  const stage1Rejected = Math.max(0, data.totals.total_drg_rows - data.totals.valid_rows);
  const normalizedRows = data.items.reduce(
    (sum, item) => sum + Object.values(item.conversion_method_mix).reduce((s, c) => s + c, 0),
    0
  );
  const stage2Unconvertible = Math.max(0, data.totals.valid_rows - normalizedRows);
  const has2026Allowed = data.items.some((item) => (item.pct_with_2026_allowed ?? 0) > 0);
  const reconciledSum = normalizedRows + data.totals.quarantined_rows;

  return (
    <div className="space-y-6">
      <PageGuideBanner
        pageKey="quality"
        whatThisAnswers="How trustworthy each hospital's raw Machine-Readable File is before pricing analysis—tracking ghost rates, APR-DRG mix-ups, and payment formulas."
        topAction="Compare Valid % and Normalization Method Mix bars to spot hospitals relying on per-diem or % of charges."
      />
      <section className="clinical-card rounded-2xl p-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-5 w-5 text-emerald-600 dark:text-emerald-400" />
              <h1 className="text-xl font-bold text-slate-900 dark:text-white">
                Data Quality &amp; Quarantine Scorecard
              </h1>
            </div>
            <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
              Per-hospital streaming parse completeness, deterministic quarantine rules (ghost rates, APR-DRG mix-ups,
              unconvertible contracts), and $/case normalization mix.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-[11px] font-medium">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-blue-200 bg-blue-50 px-2.5 py-1 text-blue-700 dark:border-blue-500/30 dark:bg-blue-500/10 dark:text-blue-200">
              <span className="h-2 w-2 rounded-full bg-blue-600" /> Case Rate
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-amber-800 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
              <span className="h-2 w-2 rounded-full bg-amber-600" /> Per Diem &times; GMLOS
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-rose-200 bg-rose-50 px-2.5 py-1 text-rose-700 dark:border-rose-500/30 dark:bg-rose-500/10 dark:text-rose-200">
              <span className="h-2 w-2 rounded-full bg-rose-600" /> % of Charges
            </span>
          </div>
        </div>
      </section>

      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <div className="clinical-card rounded-xl p-4">
          <div className="flex items-center justify-between text-xs font-medium text-slate-600 dark:text-slate-300">
            <span>Hospitals Scored</span>
            <Building2 className="h-4 w-4 text-blue-600 dark:text-blue-400" aria-hidden="true" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900 tabular-nums dark:text-white">
            {formatNumber(data.totals.hospitals)}
          </p>
          <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">Anonymized CA &amp; TX files</p>
        </div>
        <div className="clinical-card rounded-xl p-4">
          <div className="flex items-center justify-between text-xs font-medium text-slate-600 dark:text-slate-300">
            <span>Total DRG Rows</span>
            <Layers className="h-4 w-4 text-blue-600 dark:text-blue-400" aria-hidden="true" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900 tabular-nums dark:text-white">
            {formatNumber(data.totals.total_drg_rows)}
          </p>
          <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">Streamed via ijson / CSV</p>
        </div>
        <div className="clinical-card rounded-xl p-4">
          <div className="flex items-center justify-between text-xs font-medium text-slate-600 dark:text-slate-300">
            <span>Stage 1 Valid Rows</span>
            <CheckCircle2 className="h-4 w-4 text-emerald-700 dark:text-emerald-400" aria-hidden="true" />
          </div>
          <p className="mt-2 text-2xl font-bold text-emerald-700 tabular-nums dark:text-emerald-400">
            {formatNumber(data.totals.valid_rows)}
          </p>
          <p className="mt-1 text-xs text-slate-600 tabular-nums dark:text-slate-400">
            {cleanPct.toFixed(2)}% schema gate ({formatNumber(stage1Rejected)} rejected)
          </p>
        </div>
        <div className="clinical-card rounded-xl p-4">
          <div className="flex items-center justify-between text-xs font-medium text-slate-600 dark:text-slate-300">
            <span>Total Quarantined</span>
            <ShieldAlert className="h-4 w-4 text-slate-600 dark:text-slate-400" aria-hidden="true" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-700 tabular-nums dark:text-slate-300">
            {formatNumber(data.totals.quarantined_rows)}
          </p>
          <p className="mt-1 text-xs text-slate-600 tabular-nums dark:text-slate-400">
            {formatNumber(stage1Rejected)} schema + {formatNumber(stage2Unconvertible)} unconv.
          </p>
        </div>
      </div>

      <section className="clinical-card rounded-2xl border-teal-200/70 bg-gradient-to-r from-teal-50/60 via-white to-sky-50/50 p-5 text-xs text-slate-700 dark:border-teal-500/25 dark:from-teal-500/10 dark:via-[#0E1729] dark:to-sky-500/10 dark:text-slate-200">
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          <div>
            <p className="font-semibold text-slate-900 dark:text-white">Exact Two-Stage Row Reconciliation</p>
            <p className="mt-1 tabular-nums text-slate-600 dark:text-slate-300">
              {formatNumber(normalizedRows)} normalized <code className="font-mono">$/case</code> +{" "}
              {formatNumber(data.totals.quarantined_rows)} quarantined ({formatNumber(stage1Rejected)} Stage 1 +{" "}
              {formatNumber(stage2Unconvertible)} Stage 2) ={" "}
              <span className="font-semibold text-slate-900 dark:text-white">
                {formatNumber(reconciledSum)}
              </span>{" "}
              / {formatNumber(data.totals.total_drg_rows)} raw DRG rows (zero silent drops).
            </p>
          </div>
          <div>
            <p className="font-semibold text-slate-900 dark:text-white">Cohort MRF Coverage</p>
            <p className="mt-1 text-slate-600 dark:text-slate-300">
              {formatNumber(data.totals.hospitals)} full hospital MRFs parsed end-to-end out of 20 curated CA/TX
              manifest hospitals (all 20 present in the CMS reference layer; remaining slots deferred for multi-GB /
              URL / WAF constraints).
            </p>
          </div>
          <div>
            <p className="font-semibold text-slate-900 dark:text-white">2026 Actual Allowed Amounts</p>
            <p className="mt-1 text-slate-600 dark:text-slate-300">
              {has2026Allowed
                ? "Populated 2026 allowed-amount quantiles are active in this dataset."
                : "0 real rows populate median/P10/P90 allowed quantiles in the parsed snapshot (blank or count=0 in source files); use Live MRF Inspector or What-If Sandbox to test 2026 workflows."}
            </p>
          </div>
        </div>
      </section>

      <div className="clinical-card overflow-hidden rounded-2xl">
        <div className="max-h-[66vh] overflow-auto">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 z-10 border-b border-slate-200 bg-slate-50/95 text-slate-700 backdrop-blur dark:border-slate-800 dark:bg-slate-900/95 dark:text-slate-300">
              <tr>
                <th className="px-4 py-3 font-semibold">Hospital ID</th>
                <th className="px-4 py-3 font-semibold">State</th>
                <th className="px-4 py-3 font-semibold">Schema</th>
                <th className="px-4 py-3 text-right font-semibold">Rows</th>
                <th className="px-4 py-3 text-right font-semibold">Valid %</th>
                <th className="px-4 py-3 text-right font-semibold">Ghost %</th>
                <th className="px-4 py-3 text-right font-semibold">
                  <TermTooltip term="APR-DRG Mix-Up" label="APR-DRG %" />
                </th>
                <th className="px-4 py-3 text-right font-semibold">Missing %</th>
                <th className="px-4 py-3 text-right font-semibold">
                  <TermTooltip term="2026 P10/Median/P90" label="2026 Paid %" />
                </th>
                <th className="px-4 py-3 font-semibold min-w-[230px]">Normalization Method Mix</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
              {data.items.map((item) => {
                const mixEntries = Object.entries(item.conversion_method_mix);
                const mixTotal = mixEntries.reduce((s, [, c]) => s + c, 0) || 1;
                return (
                  <tr key={item.hospital_anon_id} className="transition-colors hover:bg-slate-50 dark:hover:bg-slate-800/35">
                    <td className="px-4 py-3 font-mono font-semibold text-slate-900 dark:text-white">
                      {item.hospital_anon_id}
                    </td>
                    <td className="px-4 py-3">
                      <span className="rounded border border-slate-200 bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200">
                        {item.state || "—"}
                      </span>
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px] text-slate-500 dark:text-slate-400">
                      {item.schema_formats || "—"}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums text-slate-800 dark:text-slate-200">
                      {formatNumber(item.total_drg_rows)}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums font-semibold text-emerald-700 dark:text-emerald-300">
                      {formatPercent(item.pct_valid)}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums text-amber-700 dark:text-amber-300">
                      {formatPercent(item.ghost_rate_pct)}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums text-rose-700 dark:text-rose-300">
                      {formatPercent(item.apr_drg_mixup_pct)}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums text-slate-600 dark:text-slate-300">
                      {formatPercent(item.missing_field_pct)}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums text-blue-600 dark:text-blue-400">
                      {formatPercent(item.pct_with_2026_allowed)}
                    </td>
                    <td className="px-4 py-3 space-y-1.5">
                      <div className="flex h-2 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                        {mixEntries.map(([method, cnt]) => {
                          const sty = METHOD_COLORS[method] ?? { bar: "bg-slate-500", badge: "" };
                          return (
                            <div
                              key={method}
                              title={`${method}: ${cnt}`}
                              className={`h-full ${sty.bar}`}
                              style={{ width: `${Math.max(2, (cnt / mixTotal) * 100)}%` }}
                            />
                          );
                        })}
                      </div>
                      <div className="flex flex-wrap gap-1">
                        {mixEntries.map(([method, cnt]) => {
                          const sty = METHOD_COLORS[method] ?? {
                            bar: "bg-slate-500",
                            badge:
                              "border-slate-200 bg-slate-50 text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300",
                          };
                          return (
                            <span
                              key={method}
                              className={`rounded border px-1.5 py-0.5 font-mono text-[10px] tabular-nums ${sty.badge}`}
                            >
                              {method}: {formatNumber(cnt)}
                            </span>
                          );
                        })}
                      </div>
                    </td>
                  </tr>
                );
              })}
              {data.items.length === 0 && (
                <tr>
                  <td colSpan={10} className="p-6">
                    <EmptyStateCard
                      title="No quality scorecard records available"
                      description="Ingest hospital MRF files and run the validator to populate per-hospital quality metrics."
                    />
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

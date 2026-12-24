"use client";

import React, { useMemo, useState } from "react";
import { FileSearch, Upload, Play, ShieldAlert, CheckCircle2 } from "lucide-react";
import { PageGuideBanner } from "@/components/PageGuideBanner";
import { TermTooltip } from "@/components/TermTooltip";
import { formatCurrency, formatNumber } from "@/lib/format";
import {
  BUILTIN_MESSY_SNIPPETS,
  MAX_INSPECTOR_BYTES,
  runInBrowserMrfInspector,
} from "@/lib/mrf-inspector";

export default function InspectorPage() {
  const [selectedPreset, setSelectedPreset] = useState<string>("messy_tall_csv");
  const [rawText, setRawText] = useState<string>(BUILTIN_MESSY_SNIPPETS.messy_tall_csv.content);
  const [formatHint, setFormatHint] = useState<"csv" | "json">("csv");
  const [fileName, setFileName] = useState<string>("builtin_messy_tall_csv.csv");
  const [error, setError] = useState<string | null>(null);

  const result = useMemo(() => {
    try {
      setError(null);
      return runInBrowserMrfInspector(rawText, formatHint);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to inspect snippet");
      return null;
    }
  }, [rawText, formatHint]);

  const handleLoadPreset = (key: string) => {
    const preset = BUILTIN_MESSY_SNIPPETS[key];
    if (!preset) return;
    setSelectedPreset(key);
    setFormatHint(preset.format);
    setFileName(`${key}.${preset.format}`);
    setRawText(preset.content);
  };

  const handleFileUpload = async (file: File | undefined) => {
    if (!file) return;
    if (file.size > MAX_INSPECTOR_BYTES) {
      setError(`File '${file.name}' is ${(file.size / (1024 * 1024)).toFixed(2)} MB (limit: 5 MB).`);
      return;
    }
    const text = await file.text();
    const isJson =
      file.name.toLowerCase().endsWith(".json") || text.trim().startsWith("{") || text.trim().startsWith("[");
    setFormatHint(isJson ? "json" : "csv");
    setFileName(file.name);
    setRawText(text);
  };

  return (
    <div className="space-y-6">
      <PageGuideBanner
        pageKey="inspector"
        whatThisAnswers="How MediRate AI catches fake $9,999,999 ghost rates, APR-DRG mix-ups, and bad 2026 quantiles while converting good rows into $/case."
        topAction="Click one of the built-in messy hospital snippets (or drop your own CSV/JSON) to watch quarantine rules run live."
      />
      <section className="clinical-card rounded-2xl p-6">
        <div className="flex items-center gap-2">
          <FileSearch className="h-5 w-5 text-blue-600 dark:text-blue-400" />
          <h1 className="text-xl font-bold text-slate-900 dark:text-white">
            Live &ldquo;Test-Your-Own Messy MRF&rdquo; Mini-Inspector
          </h1>
        </div>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Runs our deterministic Quality Gate and $/Case Normalizer 100% in-browser (zero server upload or storage).
          Load a built-in messy hospital snippet or drop a CSV/JSON file (&lt;5 MB).
        </p>
      </section>

      {/* Preset & File Controls */}
      <div className="clinical-card grid grid-cols-1 gap-4 rounded-2xl p-5 lg:grid-cols-12">
        <div className="space-y-2 lg:col-span-7">
          <p className="text-xs font-semibold text-slate-700 dark:text-slate-300">Built-In Messy Hospital Snippets</p>
          <div className="flex flex-wrap gap-2">
            {Object.entries(BUILTIN_MESSY_SNIPPETS).map(([key, item]) => (
              <button
                key={key}
                type="button"
                onClick={() => handleLoadPreset(key)}
                className={`rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-colors ${
                  selectedPreset === key
                    ? "border-blue-600 bg-blue-600 text-white shadow-xs"
                    : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>

        <div className="space-y-2 lg:col-span-5">
          <p className="text-xs font-semibold text-slate-700 dark:text-slate-300">
            Or Upload Local CSV / JSON (&lt;5 MB)
          </p>
          <label className="flex cursor-pointer items-center justify-between rounded-xl border border-dashed border-slate-300 bg-slate-50 px-3 py-2 text-xs text-slate-700 hover:border-blue-500 dark:border-slate-700 dark:bg-slate-950/60 dark:text-slate-300">
            <span className="flex items-center gap-2 truncate">
              <Upload className="h-4 w-4 text-blue-600 dark:text-blue-400" />
              {fileName}
            </span>
            <span className="rounded-md border border-slate-200 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300">
              Browse
            </span>
            <input
              type="file"
              accept=".csv,.json,text/csv,application/json"
              className="hidden"
              onChange={(e) => handleFileUpload(e.target.files?.[0])}
            />
          </label>
        </div>
      </div>

      {/* Editable Snippet Area */}
      <div className="clinical-card rounded-2xl p-5 space-y-2">
        <div className="flex items-center justify-between text-xs">
          <span className="font-semibold text-slate-800 dark:text-slate-300">
            Raw MRF Snippet ({formatHint.toUpperCase()})
          </span>
          <span className="inline-flex items-center gap-1 font-medium text-emerald-700 dark:text-emerald-300">
            <Play className="h-3 w-3" /> Live client-side evaluation active
          </span>
        </div>
        <textarea
          rows={7}
          value={rawText}
          onChange={(e) => setRawText(e.target.value)}
          className="w-full rounded-xl border border-slate-200 bg-slate-50 p-3 font-mono text-[11px] text-slate-800 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-200"
        />
      </div>

      {error && (
        <div className="clinical-card rounded-2xl border-rose-200 p-4 text-xs text-rose-700 dark:border-rose-500/30 dark:text-rose-200">
          {error}
        </div>
      )}

      {result && (
        <>
          {/* Summary Breakdown Banner */}
          <div className="rounded-2xl border border-blue-200 bg-blue-50/80 p-4 dark:border-blue-500/30 dark:bg-blue-500/10">
            <p className="text-xs font-semibold uppercase tracking-wider text-blue-700 dark:text-blue-300">
              In-Browser Pipeline Result &bull; Layout: <span className="font-mono">{result.layoutDetected}</span>
            </p>
            <p className="mt-1 text-sm font-semibold text-slate-900 dark:text-white">{result.summaryBanner}</p>
          </div>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
            <div className="clinical-card rounded-xl p-3.5">
              <p className="text-[11px] font-medium uppercase text-slate-500 dark:text-slate-400">DRG Rows</p>
              <p className="mt-1 text-xl font-bold text-slate-900 tabular-nums dark:text-white">
                {formatNumber(result.drgRowsEvaluated)}
              </p>
            </div>
            <div className="clinical-card rounded-xl p-3.5">
              <p className="text-[11px] font-medium uppercase text-slate-500 dark:text-slate-400">Ghost Rates</p>
              <p className="mt-1 text-xl font-bold text-amber-600 tabular-nums dark:text-amber-300">
                {formatNumber(result.ghostRateCount)}
              </p>
            </div>
            <div className="clinical-card rounded-xl p-3.5">
              <p className="text-[11px] font-medium uppercase text-slate-500 dark:text-slate-400">
                <TermTooltip term="APR-DRG Mix-Up" label="APR-DRG Mix-Ups" />
              </p>
              <p className="mt-1 text-xl font-bold text-rose-600 tabular-nums dark:text-rose-300">
                {formatNumber(result.aprMixupCount)}
              </p>
            </div>
            <div className="clinical-card rounded-xl p-3.5">
              <p className="text-[11px] font-medium uppercase text-slate-500 dark:text-slate-400">Other Rejections</p>
              <p className="mt-1 text-xl font-bold text-slate-600 tabular-nums dark:text-slate-300">
                {formatNumber(result.missingFieldCount + result.paidIntegrityCount + result.unconvertibleCount)}
              </p>
            </div>
            <div className="clinical-card rounded-xl p-3.5">
              <p className="text-[11px] font-medium uppercase text-slate-500 dark:text-slate-400">Converted $/Case</p>
              <p className="mt-1 text-xl font-bold text-emerald-600 tabular-nums dark:text-emerald-300">
                {formatNumber(result.normalizedCount)}
              </p>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
            {/* Quarantined Rows */}
            <section className="clinical-card overflow-hidden rounded-2xl">
              <div className="flex items-center gap-2 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
                <ShieldAlert className="h-4 w-4 text-amber-600 dark:text-amber-400" />
                <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                  Quarantined Rows ({result.quarantinedCount})
                </h2>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-800 dark:bg-slate-900/60 dark:text-slate-400">
                    <tr>
                      <th className="px-3 py-2 font-semibold">Code</th>
                      <th className="px-3 py-2 font-semibold">Payer</th>
                      <th className="px-3 py-2 font-semibold">Quarantine Reason</th>
                      <th className="px-3 py-2 font-semibold">Raw Snippet</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                    {result.quarantinedRows.map((q, idx) => (
                      <tr key={`${q.rowIndex}-${q.reason}-${idx}`}>
                        <td className="px-3 py-2 font-mono font-semibold text-slate-900 whitespace-nowrap dark:text-slate-200">
                          {q.billing_code}
                        </td>
                        <td className="px-3 py-2 text-slate-700 dark:text-slate-300">{q.payer_name}</td>
                        <td className="px-3 py-2 font-mono text-[11px] font-medium text-rose-700 dark:text-rose-300">
                          {q.reason}
                        </td>
                        <td className="max-w-[14rem] truncate px-3 py-2 text-slate-500 dark:text-slate-400">
                          {q.rawSummary}
                        </td>
                      </tr>
                    ))}
                    {result.quarantinedRows.length === 0 && (
                      <tr>
                        <td colSpan={4} className="px-3 py-6 text-center text-slate-500">
                          Zero rows quarantined.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </section>

            {/* Normalized Rows */}
            <section className="clinical-card overflow-hidden rounded-2xl">
              <div className="flex items-center gap-2 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
                <CheckCircle2 className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
                <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
                  Normalized $/Case Output ({result.normalizedCount})
                </h2>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 bg-slate-50 text-slate-600 dark:border-slate-800 dark:bg-slate-900/60 dark:text-slate-400">
                    <tr>
                      <th className="px-3 py-2 font-semibold">MS-DRG</th>
                      <th className="px-3 py-2 font-semibold">Payer</th>
                      <th className="px-3 py-2 font-semibold">Method</th>
                      <th className="px-3 py-2 text-right font-semibold">$/Case</th>
                      <th className="px-3 py-2 font-semibold">Formula</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                    {result.normalizedRows.map((n, idx) => (
                      <tr key={`${n.rowIndex}-${n.ms_drg}-${idx}`}>
                        <td className="px-3 py-2 font-mono font-semibold text-blue-600 whitespace-nowrap dark:text-blue-400">
                          DRG {n.ms_drg}
                        </td>
                        <td className="px-3 py-2 text-slate-800 dark:text-slate-200">{n.payer_name}</td>
                        <td className="px-3 py-2 font-mono text-[11px] text-slate-600 dark:text-slate-300">
                          {n.conversion_method}
                        </td>
                        <td className="px-3 py-2 text-right font-semibold tabular-nums text-slate-900 dark:text-white">
                          {formatCurrency(n.normalized_dollars_per_case)}
                        </td>
                        <td className="px-3 py-2 font-mono text-[11px] text-slate-500 dark:text-slate-400">
                          {n.formula}
                        </td>
                      </tr>
                    ))}
                    {result.normalizedRows.length === 0 && (
                      <tr>
                        <td colSpan={5} className="px-3 py-6 text-center text-slate-500">
                          No convertible DRG rows found.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          </div>
        </>
      )}
    </div>
  );
}

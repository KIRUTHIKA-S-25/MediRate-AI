"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { Download, FileText, Printer, X, CheckCircle2, ArrowRight } from "lucide-react";
import {
  COMPLIANCE_BANNER_TEXT,
  formatCurrency,
  formatPercent,
  severityBadgeClass,
  severityTierLabel,
} from "@/lib/format";
import { REVIEW_STATUSES, type MathTrace, type ReviewStatus } from "@/lib/schemas";

export interface DossierAnomaly {
  id: string;
  hospital_anon_id: string;
  state: string | null;
  teaching_status: string | null;
  ms_drg: string;
  drg_description: string | null;
  peer_group: string | null;
  payer_name: string | null;
  plan_name: string | null;
  anomaly_type: string;
  severity_score: number;
  ml_anomaly_score: number | null;
  sensitivity_stability_score: number | null;
  explanation_text: string;
  root_cause_hypothesis: string;
  math_trace: MathTrace;
  review_status: ReviewStatus;
  auditor_note: string | null;
  updated_at: string | null;
}

interface RankedHypothesis {
  rank: number;
  hypothesis: string;
  confidence: "Primary" | "Secondary" | "Contextual";
  evidence: string;
}

function buildRankedHypotheses(item: DossierAnomaly): RankedHypothesis[] {
  const mt = item.math_trace;
  const list: RankedHypothesis[] = [
    {
      rank: 1,
      hypothesis: item.root_cause_hypothesis,
      confidence: "Primary",
      evidence: `Flagged via ${mt.detection_method || item.anomaly_type} (severity ${item.severity_score.toFixed(1)}/100).`,
    },
  ];

  if (mt.conversion_method === "PER_DIEM_X_GMLOS") {
    list.push({
      rank: list.length + 1,
      hypothesis: "GMLOS-based per-diem extrapolation sensitivity",
      confidence: "Secondary",
      evidence: `Converted using ${mt.conversion_formula || "per_diem × GMLOS"}; stability score ${
        item.sensitivity_stability_score !== null ? item.sensitivity_stability_score.toFixed(2) : "N/A"
      }.`,
    });
  } else if (mt.conversion_method === "PCT_OF_CHARGES") {
    list.push({
      rank: list.length + 1,
      hypothesis: "Chargemaster multiplier amplification",
      confidence: "Secondary",
      evidence: `Percent-of-charges contract (${mt.conversion_formula || "pct × gross"}) is directly exposed to chargemaster inflation.`,
    });
  }

  if (mt.confidence_boosted && item.ml_anomaly_score !== null) {
    list.push({
      rank: list.length + 1,
      hypothesis: "Multi-feature pricing profile divergence (ML-confirmed)",
      confidence: "Secondary",
      evidence: `IsolationForest agreed with statistical/structural rules (ML score ${item.ml_anomaly_score.toFixed(1)}/100).`,
    });
  }

  if (mt.pct_of_medicare !== null && mt.pct_of_medicare !== undefined && mt.pct_of_medicare >= 250) {
    list.push({
      rank: list.length + 1,
      hypothesis: "Commercial market leverage or outlier stop-loss threshold",
      confidence: "Contextual",
      evidence: `Rate equals ${mt.pct_of_medicare.toFixed(0)}% of hospital Medicare IPPS benchmark.`,
    });
  }

  return list;
}

function deriveRawEntryText(mt: MathTrace): string {
  const method = mt.conversion_method || "CASE_RATE";
  const norm = mt.normalized_dollars_per_case;
  const mult = mt.conversion_multiplier;
  if (method === "PER_DIEM_X_GMLOS" && norm && mult && mult > 0) {
    return `${formatCurrency(norm / mult)}/day per diem`;
  }
  if (method === "PCT_OF_CHARGES" && mult && mult > 0) {
    return `${(mult * 100).toFixed(1)}% of gross charges`;
  }
  if (method === "ESTIMATED_ALLOWED") {
    return `${formatCurrency(norm)} estimated allowed`;
  }
  return `${formatCurrency(norm)} case rate`;
}

function buildMarkdownBrief(
  item: DossierAnomaly,
  hypotheses: RankedHypothesis[],
  status: ReviewStatus,
  note: string
): string {
  const mt = item.math_trace;
  return `# Audit Dossier Brief — ${item.hospital_anon_id} | MS-DRG ${item.ms_drg}

> **Compliance Notice:** ${COMPLIANCE_BANNER_TEXT}

- **Anomaly ID:** \`${item.id}\`
- **Hospital (Anonymized):** \`${item.hospital_anon_id}\` (${item.state || "N/A"}, ${item.teaching_status || "Peer"})
- **MS-DRG:** \`${item.ms_drg}\` — ${item.drg_description || "N/A"}
- **Payer / Plan:** ${item.payer_name || "N/A"} ${item.plan_name ? `(${item.plan_name})` : ""}
- **Anomaly Type:** \`${item.anomaly_type}\` | **Severity:** ${severityTierLabel(item.severity_score)} (${item.severity_score.toFixed(1)}/100)
- **Triage Disposition:** \`${status}\`
- **Auditor Note:** ${note || "_None recorded_"}

## 1. Step-by-Step Math Lineage

1. **Raw MRF Entry:** ${deriveRawEntryText(mt)}
2. **Quality Gate:** Passed (excluded ghost rates, APR-DRG contamination, and invalid 2026 quantiles)
3. **Normalization (${mt.conversion_method || "CASE_RATE"}):** ${mt.conversion_formula || formatCurrency(mt.normalized_dollars_per_case)} → **${formatCurrency(mt.normalized_dollars_per_case)}**
4. **Wage-Index Adjustment:** **${formatCurrency(mt.wage_adj_dollars)}** (wage-adjusted $/case)
5. **Peer Median & Robust Z-Score:** Peer median **${formatCurrency(mt.wage_adjusted_peer_median)}** | Robust Z = **${mt.peer_robust_z !== null && mt.peer_robust_z !== undefined ? mt.peer_robust_z.toFixed(2) : "N/A"}** | Medicare = **${formatPercent(mt.pct_of_medicare)}**
6. **ML Confirmation Score:** ${item.ml_anomaly_score !== null ? `${item.ml_anomaly_score.toFixed(1)}/100` : "Not scored"} (${mt.confidence_boosted ? "ML Confirmed" : "Statistical/Structural"})

## 2. Plain-English Audit Explanation

${item.explanation_text}

## 3. Ranked Root-Cause Hypotheses

${hypotheses.map((h) => `${h.rank}. **[${h.confidence}] ${h.hypothesis}** — ${h.evidence}`).join("\n")}
`;
}

function triageLabel(st: ReviewStatus): string {
  switch (st) {
    case "investigating":
      return "Investigating";
    case "confirmed_lead":
      return "Confirmed Lead";
    case "false_positive":
      return "False Positive — Method Artifact";
    default:
      return "Unreviewed";
  }
}

export function AuditDossierDrawer({
  anomaly,
  onClose,
  onSaved,
}: {
  anomaly: DossierAnomaly | null;
  onClose: () => void;
  onSaved: () => Promise<void> | void;
}) {
  const [status, setStatus] = useState<ReviewStatus>("unreviewed");
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (anomaly) {
      setStatus(anomaly.review_status);
      setNote(anomaly.auditor_note ?? "");
      setFeedback(null);
      closeBtnRef.current?.focus();
    }
  }, [anomaly]);

  useEffect(() => {
    if (!anomaly) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [anomaly, onClose]);

  const hypotheses = useMemo(() => (anomaly ? buildRankedHypotheses(anomaly) : []), [anomaly]);

  if (!anomaly) return null;

  const mt = anomaly.math_trace;

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setFeedback(null);
    try {
      const res = await fetch(`/api/reviews/${encodeURIComponent(anomaly.id)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ review_status: status, auditor_note: note }),
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.error || "Failed to save triage status");
      setFeedback(
        json.persisted === "memory_session"
          ? "Saved in active session (set DATABASE_URL for permanent Postgres persistence)."
          : "Saved to Postgres."
      );
      await onSaved();
    } catch (err) {
      setFeedback(err instanceof Error ? err.message : "Save failed");
    } finally {
      setSaving(false);
    }
  };

  const handleDownloadMd = () => {
    const md = buildMarkdownBrief(anomaly, hypotheses, status, note);
    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `audit_brief_${anomaly.hospital_anon_id}_DRG${anomaly.ms_drg}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handlePrintPdf = () => {
    const printWin = window.open("", "_blank", "width=880,height=720");
    if (!printWin) return;
    const hypHtml = hypotheses
      .map(
        (h) =>
          `<li><strong>[${h.confidence}] ${h.hypothesis}</strong> — ${h.evidence}</li>`
      )
      .join("");
    printWin.document.write(`<!doctype html>
<html>
<head>
  <title>Audit Brief — ${anomaly.hospital_anon_id} DRG ${anomaly.ms_drg}</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; color: #0f172a; margin: 32px; line-height: 1.5; }
    .banner { background: #fef3c7; border: 1px solid #f59e0b; padding: 10px 14px; font-size: 12px; margin-bottom: 20px; }
    h1 { font-size: 20px; margin: 0 0 6px; }
    h2 { font-size: 14px; margin: 20px 0 8px; border-bottom: 1px solid #cbd5e1; padding-bottom: 4px; text-transform: uppercase; letter-spacing: .04em; color: #334155; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 8px; }
    td, th { border: 1px solid #cbd5e1; padding: 6px 10px; text-align: left; }
    th { background: #f1f5f9; }
    .meta { font-size: 13px; color: #475569; margin-bottom: 14px; }
    @media print { body { margin: 16px; } }
  </style>
</head>
<body>
  <div class="banner">${COMPLIANCE_BANNER_TEXT}</div>
  <h1>Audit Dossier Brief — ${anomaly.hospital_anon_id} | MS-DRG ${anomaly.ms_drg}</h1>
  <div class="meta">
    Payer: <strong>${anomaly.payer_name || "N/A"}</strong> &bull;
    Anomaly: <strong>${anomaly.anomaly_type}</strong> &bull;
    Severity: <strong>${severityTierLabel(anomaly.severity_score)} (${anomaly.severity_score.toFixed(1)}/100)</strong> &bull;
    Disposition: <strong>${triageLabel(status)}</strong>
  </div>
  <h2>1. Step-by-Step Math Lineage</h2>
  <table>
    <tr><th>Step</th><th>Detail</th></tr>
    <tr><td>1. Raw MRF Entry</td><td>${deriveRawEntryText(mt)}</td></tr>
    <tr><td>2. Quality Gate</td><td>Passed (non-ghost, MS-DRG verified, valid quantiles)</td></tr>
    <tr><td>3. Normalization (${mt.conversion_method || "CASE_RATE"})</td><td>${mt.conversion_formula || "Direct"} &rarr; <strong>${formatCurrency(mt.normalized_dollars_per_case)}</strong></td></tr>
    <tr><td>4. Wage Adjustment</td><td><strong>${formatCurrency(mt.wage_adj_dollars)}</strong> (wage-adjusted $/case)</td></tr>
    <tr><td>5. Peer &amp; Medicare Benchmark</td><td>Peer Median ${formatCurrency(mt.wage_adjusted_peer_median)} &bull; Robust Z = ${mt.peer_robust_z?.toFixed(2) ?? "N/A"} &bull; ${formatPercent(mt.pct_of_medicare)} Medicare</td></tr>
    <tr><td>6. ML Confirmation</td><td>${anomaly.ml_anomaly_score !== null ? `${anomaly.ml_anomaly_score.toFixed(1)}/100` : "N/A"} (${mt.confidence_boosted ? "Confirmed" : "Not triggered"})</td></tr>
  </table>
  <h2>2. Plain-English Audit Explanation</h2>
  <p>${anomaly.explanation_text}</p>
  <h2>3. Ranked Root-Cause Hypotheses</h2>
  <ol>${hypHtml}</ol>
  <h2>4. Auditor Disposition &amp; Notes</h2>
  <p><strong>Status:</strong> ${triageLabel(status)}<br/><strong>Notes:</strong> ${note || "None recorded."}</p>
  <script>window.onload = function() { window.print(); };</script>
</body>
</html>`);
    printWin.document.close();
  };

  return (
    <div
      className="animate-backdrop-in fixed inset-0 z-50 flex justify-end bg-slate-900/45 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-labelledby="dossier-drawer-title"
      onClick={onClose}
    >
      <div
        className="animate-drawer-in flex h-full w-full max-w-2xl flex-col border-l border-slate-200 bg-white shadow-2xl dark:border-slate-800 dark:bg-[#0B1120]"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-4 border-b border-slate-200 px-6 py-4 dark:border-slate-800">
          <div>
            <div className="flex items-center gap-2 text-xs">
              <span className="font-mono font-semibold text-blue-700 dark:text-blue-400">{anomaly.hospital_anon_id}</span>
              <span className="text-slate-500">&bull;</span>
              <span className="font-mono text-slate-800 dark:text-slate-200">DRG {anomaly.ms_drg}</span>
              <span className="text-slate-500">&bull;</span>
              <span className="text-slate-700 dark:text-slate-300">{anomaly.payer_name}</span>
            </div>
            <h2 id="dossier-drawer-title" className="mt-1 text-base font-bold text-slate-900 dark:text-white">
              {anomaly.anomaly_type}
            </h2>
            <p className="text-xs text-slate-600 dark:text-slate-300">{anomaly.drg_description}</p>
          </div>

          <div className="flex items-center gap-2">
            <span
              className={`rounded-md border px-2 py-0.5 text-xs font-semibold tabular-nums ${severityBadgeClass(
                anomaly.severity_score
              )}`}
            >
              {severityTierLabel(anomaly.severity_score)} ({anomaly.severity_score.toFixed(1)})
            </span>
            <button
              ref={closeBtnRef}
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-100 hover:text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white"
              aria-label="Close audit dossier drawer (Escape)"
              title="Close (Esc)"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* Scrollable Content */}
        <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5 text-xs">
          {/* Step-by-Step Math Lineage */}
          <section className="space-y-2.5">
            <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              Step-by-Step Math Lineage
            </h3>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <div className="clinical-subcard rounded-lg p-3">
                <p className="text-[10px] uppercase text-slate-500">1. Raw MRF Entry</p>
                <p className="mt-1 font-mono text-slate-900 tabular-nums dark:text-slate-200">{deriveRawEntryText(mt)}</p>
              </div>
              <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 p-3 dark:border-emerald-500/20 dark:bg-emerald-500/5">
                <p className="text-[10px] uppercase text-emerald-700 dark:text-emerald-400/80">2. Quality Gate</p>
                <p className="mt-1 flex items-center gap-1 font-semibold text-emerald-700 dark:text-emerald-300">
                  <CheckCircle2 className="h-3.5 w-3.5" /> Passed (Non-Ghost, MS-DRG Verified)
                </p>
              </div>
              <div className="clinical-subcard rounded-lg p-3">
                <p className="text-[10px] uppercase text-slate-500">
                  3. Normalization ({mt.conversion_method || "CASE_RATE"})
                </p>
                <p className="mt-1 font-mono font-semibold text-slate-900 tabular-nums dark:text-white">
                  {mt.conversion_formula ? (
                    <>
                      {mt.conversion_formula} <ArrowRight className="inline h-3 w-3 text-slate-400" />{" "}
                      {formatCurrency(mt.normalized_dollars_per_case)}
                    </>
                  ) : (
                    formatCurrency(mt.normalized_dollars_per_case)
                  )}
                </p>
              </div>
              <div className="clinical-subcard rounded-lg p-3">
                <p className="text-[10px] uppercase text-slate-500">4. Wage Adjustment</p>
                <p className="mt-1 font-mono font-semibold text-blue-600 tabular-nums dark:text-blue-400">
                  {formatCurrency(mt.wage_adj_dollars)} wage-adj $/case
                </p>
              </div>
              <div className="clinical-subcard rounded-lg p-3">
                <p className="text-[10px] uppercase text-slate-500">5. Peer Median &amp; Robust Z</p>
                <p className="mt-1 font-mono text-slate-900 tabular-nums dark:text-slate-200">
                  Peer {formatCurrency(mt.wage_adjusted_peer_median)} &bull; z=
                  {mt.peer_robust_z?.toFixed(2) ?? "N/A"} &bull; {formatPercent(mt.pct_of_medicare)} Medicare
                </p>
              </div>
              <div className="clinical-subcard rounded-lg p-3">
                <p className="text-[10px] uppercase text-slate-500">6. ML Confirmation Score</p>
                <p className="mt-1 font-mono text-slate-900 tabular-nums dark:text-slate-200">
                  {anomaly.ml_anomaly_score !== null ? `${anomaly.ml_anomaly_score.toFixed(1)} / 100` : "Not scored"}
                  {mt.confidence_boosted && (
                    <span className="ml-2 rounded border border-rose-200 bg-rose-50 px-1.5 py-0.5 text-[10px] font-medium text-rose-700 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-200">
                      Confirmed
                    </span>
                  )}
                </p>
              </div>
            </div>
          </section>

          {/* Plain-English Narrative */}
          <section className="clinical-subcard rounded-xl p-4">
            <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              Plain-English Audit Explanation
            </h3>
            <p className="mt-2 text-sm leading-relaxed text-slate-800 dark:text-slate-100">{anomaly.explanation_text}</p>
          </section>

          {/* Ranked Root-Cause Hypotheses */}
          <section className="space-y-2">
            <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              Ranked Root-Cause Hypotheses
            </h3>
            <div className="space-y-2">
              {hypotheses.map((h) => (
                <div key={h.rank} className="clinical-subcard rounded-lg p-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-slate-900 dark:text-white">
                      {h.rank}. {h.hypothesis}
                    </span>
                    <span className="rounded border border-blue-200 bg-blue-50 px-1.5 py-0.5 text-[10px] font-medium text-blue-700 dark:border-slate-700 dark:bg-slate-900 dark:text-blue-300">
                      {h.confidence}
                    </span>
                  </div>
                  <p className="mt-1 text-slate-600 dark:text-slate-400">{h.evidence}</p>
                </div>
              ))}
            </div>
          </section>

          {/* Export Brief Buttons */}
          <section className="clinical-subcard flex flex-wrap items-center gap-2 rounded-xl p-3">
            <span className="mr-auto flex items-center gap-1.5 font-semibold text-slate-700 dark:text-slate-300">
              <FileText className="h-4 w-4 text-blue-600 dark:text-blue-400" />
              Export Audit Brief
            </span>
            <button
              type="button"
              onClick={handleDownloadMd}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              <Download className="h-3.5 w-3.5" /> Download .md
            </button>
            <button
              type="button"
              onClick={handlePrintPdf}
              className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 font-medium text-blue-700 hover:bg-blue-100 dark:border-blue-500/40 dark:bg-blue-500/15 dark:text-blue-200"
            >
              <Printer className="h-3.5 w-3.5" /> Print-Ready PDF
            </button>
          </section>

          {/* Live DB-Backed Triage Form */}
          <form onSubmit={handleSave} className="clinical-subcard space-y-3 rounded-xl p-4">
            <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              Auditor Triage Disposition
            </h3>
            <div>
              <label className="block font-medium text-slate-700 dark:text-slate-300">Disposition Status</label>
              <select
                value={status}
                onChange={(e) => setStatus(e.target.value as ReviewStatus)}
                className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
              >
                {REVIEW_STATUSES.map((st) => (
                  <option key={st} value={st}>
                    {triageLabel(st)}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block font-medium text-slate-700 dark:text-slate-300">Auditor Note</label>
              <textarea
                rows={3}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Document contract verification, stop-loss trigger, or method artifact finding..."
                className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
              />
            </div>
            <div className="flex items-center justify-between gap-2">
              <button
                type="submit"
                disabled={saving}
                className="rounded-lg bg-blue-600 px-3.5 py-1.5 font-medium text-white shadow-xs hover:bg-blue-700 disabled:opacity-50"
              >
                {saving ? "Saving..." : "Save Disposition"}
              </button>
              {feedback && <span className="font-medium text-emerald-700 dark:text-emerald-300">{feedback}</span>}
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}

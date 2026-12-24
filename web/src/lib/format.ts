import type { ReviewStatus } from "@/lib/schemas";

export const COMPLIANCE_BANNER_TEXT =
  "Investigation leads derived from public hospital MRFs and CMS benchmarks — rate anomalies do not prove overpayment. Hospital identities are anonymized.";

export function formatCurrency(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(value);
}

export function formatPercent(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value.toFixed(digits)}%`;
}

export function formatNumber(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return new Intl.NumberFormat("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

export function formatConversionMath(
  method: string | null | undefined,
  normalizedDollars: number | null | undefined,
  rawRate?: number | null,
  multiplier?: number | null
): string {
  const m = method || "CASE_RATE";
  if (m === "PER_DIEM_X_GMLOS") {
    const mult = multiplier && multiplier > 0 ? multiplier : null;
    const daily =
      rawRate && rawRate > 0
        ? rawRate
        : normalizedDollars && mult
        ? normalizedDollars / mult
        : null;
    if (daily !== null && mult !== null) {
      return `${formatCurrency(daily)}/day × ${mult.toFixed(1)} GMLOS`;
    }
    return "Per-diem × GMLOS";
  }
  if (m === "PCT_OF_CHARGES") {
    if (multiplier && multiplier > 0) {
      return `${(multiplier * 100).toFixed(1)}% × Gross Charge`;
    }
    if (rawRate && rawRate > 0) {
      return `${rawRate.toFixed(1)}% × Gross Charge`;
    }
    return "% of Gross Charges";
  }
  if (m === "ESTIMATED_ALLOWED") {
    return "Algorithm estimated allowed";
  }
  return `${formatCurrency(rawRate ?? normalizedDollars)} fixed case rate`;
}

export function severityBadgeClass(score: number): string {
  if (score >= 75) {
    return "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-300";
  }
  if (score >= 45) {
    return "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-300";
  }
  return "border-slate-200 bg-slate-100 text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300";
}

export function severityTierLabel(score: number): "High" | "Medium" | "Watch" {
  if (score >= 75) return "High";
  if (score >= 45) return "Medium";
  return "Watch";
}

export function getStabilityBadge(
  stabilityScore: number | null | undefined,
  conversionMethod?: string | null
): { label: "Survives What-If" | "LOS-Sensitive"; isStable: boolean; detail: string } {
  const isLosSensitive =
    conversionMethod === "PER_DIEM_X_GMLOS" ||
    (stabilityScore !== null && stabilityScore !== undefined && stabilityScore < 0.85);
  if (isLosSensitive) {
    return {
      label: "LOS-Sensitive",
      isStable: false,
      detail:
        stabilityScore !== null && stabilityScore !== undefined
          ? `Sensitivity stability ${(stabilityScore * 100).toFixed(0)}% (depends on LOS/assumption band)`
          : "Depends on per-diem GMLOS duration assumption",
    };
  }
  return {
    label: "Survives What-If",
    isStable: true,
    detail:
      stabilityScore !== null && stabilityScore !== undefined
        ? `Sensitivity stability ${(stabilityScore * 100).toFixed(0)}% across LOS/CCR/Wage grid`
        : "Fixed or non-LOS contract invariant across LOS sliders",
  };
}

export function reviewStatusBadgeClass(status: ReviewStatus | string): string {
  switch (status) {
    case "confirmed_lead":
      return "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-300";
    case "investigating":
      return "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-300";
    case "false_positive":
      return "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-300";
    default:
      return "border-slate-200 bg-slate-100 text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300";
  }
}

export function reviewStatusLabel(status: string): string {
  switch (status) {
    case "confirmed_lead":
      return "Confirmed Lead";
    case "investigating":
      return "Investigating";
    case "false_positive":
      return "False Positive";
    default:
      return "Unreviewed";
  }
}

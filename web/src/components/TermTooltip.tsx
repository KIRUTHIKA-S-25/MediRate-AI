"use client";

import React, { useEffect, useRef, useState } from "react";
import { HelpCircle } from "lucide-react";

export type GlossaryTermKey =
  | "MS-DRG"
  | "GMLOS"
  | "AMLOS"
  | "CCR"
  | "Wage Index"
  | "MAD Robust Z-Score"
  | "APR-DRG Mix-Up"
  | "2026 P10/Median/P90";

interface GlossaryEntry {
  title: string;
  definition: string;
  example: string;
}

export const GLOSSARY: Record<GlossaryTermKey, GlossaryEntry> = {
  "MS-DRG": {
    title: "Medicare Severity Diagnosis-Related Group",
    definition:
      "Fixed inpatient hospital case-payment classification grouping stays with similar clinical conditions and resource needs.",
    example: "Example: DRG 871 (Sepsis with Major Complications) has weight 1.9621 vs. 1.0310 for DRG 872.",
  },
  GMLOS: {
    title: "Geometric Mean Length of Stay",
    definition:
      "CMS typical hospital stay duration (in days), damped against extreme long-stay outliers. Used to convert daily per-diem rates into $/case.",
    example: "Example: $4,200/day per diem × 4.9 GMLOS days = $20,580 normalized case rate.",
  },
  AMLOS: {
    title: "Arithmetic Mean Length of Stay",
    definition:
      "Simple average stay duration across Medicare cases; usually longer than GMLOS because complex cases pull the mean upward.",
    example: "Example: Switching DRG 871 from 4.9d GMLOS to 6.3d AMLOS tests upper-bound per-diem exposure.",
  },
  CCR: {
    title: "Cost-to-Charge Ratio (HCRIS)",
    definition:
      "Hospital-level ratio from CMS cost reports converting inflated chargemaster gross prices back into estimated actual delivery cost.",
    example: "Example: $100,000 gross charge × 0.25 CCR = $25,000 estimated hospital cost.",
  },
  "Wage Index": {
    title: "CMS Geographic Wage Index",
    definition:
      "Area labor-cost multiplier published by CMS IPPS so high-wage metros (CA) can be fairly compared with lower-wage regions (TX).",
    example: "Example: Dividing by (0.676 × Wage Index + 0.324) removes local nurse/staff pay differences.",
  },
  "MAD Robust Z-Score": {
    title: "Median Absolute Deviation Z-Score",
    definition:
      "Outlier score using median and MAD instead of mean/SD so extreme ghost or chargemaster rates do not distort peer baselines.",
    example: "Example: A robust z-score above +3.5 with ≥$3,000 gap flags a high-confidence rate outlier.",
  },
  "APR-DRG Mix-Up": {
    title: "All-Patient Refined DRG Contamination",
    definition:
      "Occur when hospitals place Medicaid/pediatric APR-DRG codes (with 1–4 severity suffixes like 383-4) into MS-DRG fields.",
    example: "Example: Comparing APR-DRG 383-4 directly against Medicare MS-DRG 383 creates false anomalies; quarantined cleanly.",
  },
  "2026 P10/Median/P90": {
    title: "2026 Actual Allowed Percentiles",
    definition:
      "CMS v3.0 transparency quantiles showing the 10th percentile, median, and 90th percentile of actual claims paid when volume ≥ 11.",
    example: "Example: Contracted $24k vs. 2026 P90 of $85k suggests stop-loss charge carve-outs are triggering.",
  },
};

export function TermTooltip({
  term,
  label,
  className = "",
}: {
  term: GlossaryTermKey;
  label?: string;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLSpanElement | null>(null);
  const entry = GLOSSARY[term];

  useEffect(() => {
    if (!open) return;
    const handleOutside = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", handleOutside);
    document.addEventListener("keydown", handleEsc);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      document.removeEventListener("keydown", handleEsc);
    };
  }, [open]);

  return (
    <span
      ref={ref}
      className={`relative inline-flex items-center gap-1 ${className}`}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          setOpen((v) => !v);
        }}
        className="inline-flex items-center gap-1 border-b border-dotted border-slate-400 font-medium text-inherit hover:border-blue-600 hover:text-blue-600 focus:outline-none dark:border-slate-500 dark:hover:text-blue-400"
        aria-expanded={open}
        aria-label={`Explain ${term}`}
      >
        <span>{label ?? term}</span>
        <HelpCircle className="h-3 w-3 shrink-0 text-slate-600 dark:text-slate-400" aria-hidden="true" />
      </button>

      {open && (
        <span
          role="tooltip"
          className="absolute left-0 top-full z-50 mt-1.5 w-72 rounded-xl border border-slate-200 bg-white p-3 text-left text-xs normal-case tracking-normal shadow-lg dark:border-slate-700 dark:bg-slate-900"
        >
          <span className="block font-semibold text-slate-900 dark:text-white">{entry.title}</span>
          <span className="mt-1 block leading-relaxed text-slate-600 dark:text-slate-300">{entry.definition}</span>
          <span className="mt-1.5 block rounded-md bg-slate-50 px-2 py-1 text-[11px] text-blue-700 dark:bg-slate-800 dark:text-blue-300">
            {entry.example}
          </span>
        </span>
      )}
    </span>
  );
}

"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { AlertCircle, Sliders } from "lucide-react";
import { PageGuideBanner } from "@/components/PageGuideBanner";
import { RealityGapChart } from "@/components/RealityGapChart";
import { SensitivitySandbox, type SandboxRow } from "@/components/SensitivitySandbox";
import { SeverityChainChart } from "@/components/SeverityChainChart";
import { TablePageSkeleton } from "@/components/UiPrimitives";

function SandboxContent() {
  const searchParams = useSearchParams();
  const initialDrg = searchParams.get("drg") || "ALL";
  const [rows, setRows] = useState<SandboxRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/sandbox")
      .then(async (res) => {
        const json = await res.json();
        if (!res.ok) throw new Error(json.error || "Failed to load sandbox data");
        return json.rows as SandboxRow[];
      })
      .then((loaded) => {
        setRows(loaded);
        setError(null);
      })
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load sandbox data"));
  }, []);

  if (error) {
    return (
      <div className="clinical-card rounded-2xl border-rose-200 p-5 text-sm text-rose-700 dark:border-rose-500/30 dark:text-rose-200">
        <div className="flex items-center gap-2 font-semibold">
          <AlertCircle className="h-4 w-4" /> Database Connection Notice
        </div>
        <p className="mt-1 text-xs">{error}</p>
      </div>
    );
  }

  if (!rows) {
    return <TablePageSkeleton cards={3} rows={8} />;
  }

  return (
    <div className="space-y-6">
      <PageGuideBanner
        pageKey="sandbox"
        whatThisAnswers="Whether flagged rate outliers stay extreme when length-of-stay, cost-to-charge, and regional wage-share assumptions change."
        topAction="Toggle between GMLOS and AMLOS or drag the CCR and Wage-Index sliders to isolate Assumption-Proof leads."
      />
      <section className="clinical-card rounded-2xl p-6">
        <div className="flex items-center gap-2">
          <Sliders className="h-5 w-5 text-blue-600 dark:text-blue-400" />
          <h1 className="text-xl font-bold text-slate-900 dark:text-white">
            What-If Sandbox: Sensitivity, Severity &amp; 2026 Reality
          </h1>
        </div>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Live stress-testing of LOS/CCR/Wage-Index normalization assumptions, clinical severity-ladder arbitrage, and
          2026 paid vs. contracted divergence.
        </p>
      </section>

      <SensitivitySandbox rows={rows} initialDrg={initialDrg} />
      <SeverityChainChart rows={rows} />
      <RealityGapChart rows={rows} />
    </div>
  );
}

export default function SandboxPage() {
  return (
    <Suspense fallback={<TablePageSkeleton cards={3} rows={8} />}>
      <SandboxContent />
    </Suspense>
  );
}

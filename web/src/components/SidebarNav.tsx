"use client";

import React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  AlertTriangle,
  BarChart3,
  FileSearch,
  ShieldCheck,
  Sliders,
} from "lucide-react";

export interface NavItemConfig {
  href: string;
  title: string;
  subtitle: string;
  tooltip: string;
  icon: React.ComponentType<{ className?: string }>;
  showLeadCount?: boolean;
}

export const SIDEBAR_NAV_ITEMS: NavItemConfig[] = [
  {
    href: "/",
    title: "Executive Overview",
    subtitle: "Top DRGs & hospital price map",
    tooltip: "Compare top inpatient DRGs, signal composition, and CA/TX hospital multiples at a glance.",
    icon: BarChart3,
  },
  {
    href: "/anomalies",
    title: "Flagged Leads",
    subtitle: "Unusual rates & plain-English reasons",
    tooltip: "Review prioritized rate anomalies, open step-by-step math dossiers, and record auditor triage.",
    icon: AlertTriangle,
    showLeadCount: true,
  },
  {
    href: "/drg-explorer",
    title: "Severity & 2026 Reality",
    subtitle: "Inverted tiers & actual paid gaps",
    tooltip: "Inspect peer rate spreads, clinical severity inversions, and 2026 allowed-amount gaps by DRG.",
    icon: Activity,
  },
  {
    href: "/sandbox",
    title: "What-If Sandbox",
    subtitle: "Test LOS, CCR & wage assumptions",
    tooltip: "Adjust length-of-stay, CCR, and labor-share sliders to find assumption-proof leads.",
    icon: Sliders,
  },
  {
    href: "/quality",
    title: "Data Quality & Traps",
    subtitle: "Ghost rates & APR-DRG scorecard",
    tooltip: "Audit per-hospital MRF completeness, quarantined trap rows, and payment method mix.",
    icon: ShieldCheck,
  },
  {
    href: "/inspector",
    title: "Live MRF Inspector",
    subtitle: "Scan messy sample files yourself",
    tooltip: "Drop a CSV or JSON snippet in-browser to watch quality quarantine and normalization live.",
    icon: FileSearch,
  },
];

export function SidebarNav({
  anomalyCount,
  onNavigate,
}: {
  anomalyCount: number | null;
  onNavigate?: () => void;
}) {
  const pathname = usePathname();

  return (
    <nav className="space-y-1.5" aria-label="Primary sidebar navigation">
      {SIDEBAR_NAV_ITEMS.map((item) => {
        const Icon = item.icon;
        const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);

        return (
          <Link
            key={item.href}
            href={item.href}
            onClick={onNavigate}
            title={item.tooltip}
            aria-current={active ? "page" : undefined}
            className={`group relative flex items-start gap-3 rounded-xl px-3 py-2.5 transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-teal-400 ${
              active
                ? "bg-gradient-to-r from-teal-500 to-teal-600 text-white shadow-md shadow-teal-900/35"
                : "text-slate-200 hover:bg-white/10 hover:text-white"
            }`}
          >
            <div
              className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg transition-colors ${
                active
                  ? "bg-white/20 text-white"
                  : "bg-white/[0.07] text-teal-300/90 group-hover:bg-teal-500/20 group-hover:text-teal-200"
              }`}
            >
              <Icon className="h-4 w-4" aria-hidden="true" />
            </div>

            <div className="min-w-0 flex-1">
              <div className="flex items-center justify-between gap-2">
                <span
                  className={`truncate text-xs font-semibold ${
                    active ? "text-white" : "text-slate-100"
                  }`}
                >
                  {item.title}
                </span>
                {item.showLeadCount && anomalyCount !== null && (
                  <span
                    className={`rounded-full px-1.5 py-0.5 text-[10px] font-bold tabular-nums ${
                      active
                        ? "bg-white/25 text-white"
                        : "bg-rose-500/20 text-rose-200 border border-rose-400/30"
                    }`}
                  >
                    {anomalyCount}
                  </span>
                )}
              </div>
              <p
                className={`mt-0.5 truncate text-[11px] ${
                  active ? "text-teal-50/95" : "text-slate-400 group-hover:text-slate-200"
                }`}
              >
                {item.subtitle}
              </p>
            </div>
          </Link>
        );
      })}
    </nav>
  );
}

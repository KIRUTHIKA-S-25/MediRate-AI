"use client";

import React from "react";
import { FilterX, RotateCcw } from "lucide-react";

export function SkeletonBox({ className = "h-4 w-full" }: { className?: string }) {
  return <div className={`shimmer-skeleton rounded-lg ${className}`} />;
}

export function OverviewSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading overview metrics">
      <div className="clinical-card rounded-2xl p-6 space-y-3">
        <SkeletonBox className="h-5 w-64" />
        <SkeletonBox className="h-7 w-96 max-w-full" />
        <SkeletonBox className="h-4 w-2/3" />
      </div>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
        {Array.from({ length: 5 }).map((_, i) => (
          <div key={i} className="clinical-card rounded-xl p-4 space-y-2.5">
            <SkeletonBox className="h-3.5 w-24" />
            <SkeletonBox className="h-8 w-20" />
            <SkeletonBox className="h-3 w-32" />
          </div>
        ))}
      </div>
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="clinical-card rounded-2xl p-5 lg:col-span-5 space-y-4">
          <SkeletonBox className="h-4 w-44" />
          <div className="flex items-center gap-5">
            <SkeletonBox className="h-36 w-36 rounded-full shrink-0" />
            <div className="flex-1 space-y-2.5">
              <SkeletonBox className="h-9 w-full" />
              <SkeletonBox className="h-9 w-full" />
              <SkeletonBox className="h-9 w-full" />
            </div>
          </div>
          <SkeletonBox className="h-24 w-full" />
        </div>
        <div className="clinical-card rounded-2xl p-5 lg:col-span-7 space-y-4">
          <SkeletonBox className="h-4 w-56" />
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {Array.from({ length: 4 }).map((_, i) => (
              <SkeletonBox key={i} className="h-32 w-full rounded-xl" />
            ))}
          </div>
        </div>
      </div>
      <div className="clinical-card rounded-2xl p-5 space-y-3">
        <SkeletonBox className="h-5 w-64" />
        {Array.from({ length: 6 }).map((_, i) => (
          <SkeletonBox key={i} className="h-9 w-full" />
        ))}
      </div>
    </div>
  );
}

export function TablePageSkeleton({ cards = 4, rows = 8 }: { cards?: number; rows?: number }) {
  return (
    <div className="space-y-6" aria-busy="true">
      <div className="clinical-card rounded-2xl p-6 space-y-2.5">
        <SkeletonBox className="h-6 w-72 max-w-full" />
        <SkeletonBox className="h-4 w-1/2 max-w-full" />
      </div>
      {cards > 0 && (
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          {Array.from({ length: cards }).map((_, i) => (
            <div key={i} className="clinical-card rounded-xl p-4 space-y-2">
              <SkeletonBox className="h-3.5 w-24" />
              <SkeletonBox className="h-7 w-20" />
              <SkeletonBox className="h-3 w-28" />
            </div>
          ))}
        </div>
      )}
      <div className="clinical-card rounded-2xl p-5 space-y-3">
        {Array.from({ length: rows }).map((_, i) => (
          <SkeletonBox key={i} className="h-10 w-full" />
        ))}
      </div>
    </div>
  );
}

export function EmptyStateCard({
  title,
  description,
  onReset,
  resetLabel = "Reset Filters",
}: {
  title: string;
  description: string;
  onReset?: () => void;
  resetLabel?: string;
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-slate-200 bg-slate-50/70 px-6 py-10 text-center dark:border-slate-700 dark:bg-slate-900/40">
      <div className="flex h-10 w-10 items-center justify-center rounded-full border border-slate-200 bg-white text-slate-500 shadow-sm dark:border-slate-700 dark:bg-slate-800 dark:text-slate-400">
        <FilterX className="h-5 w-5" />
      </div>
      <h3 className="mt-3 text-sm font-semibold text-slate-900 dark:text-slate-100">{title}</h3>
      <p className="mt-1 max-w-md text-xs text-slate-500 dark:text-slate-400">{description}</p>
      {onReset && (
        <button
          type="button"
          onClick={onReset}
          className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3.5 py-1.5 text-xs font-medium text-white shadow-sm transition hover:bg-blue-700"
        >
          <RotateCcw className="h-3.5 w-3.5" />
          {resetLabel}
        </button>
      )}
    </div>
  );
}

"use client";

import React, { useEffect, useState } from "react";
import { BookOpen, Check, Info } from "lucide-react";

export function PageGuideBanner({
  pageKey,
  whatThisAnswers,
  topAction,
}: {
  pageKey: string;
  whatThisAnswers: string;
  topAction: string;
}) {
  const storageKey = `medirate_guide_dismissed_${pageKey}`;
  const [dismissed, setDismissed] = useState(false);

  useEffect(() => {
    try {
      setDismissed(localStorage.getItem(storageKey) === "1");
    } catch {
      // ignore storage access restrictions
    }
  }, [storageKey]);

  const handleDismiss = () => {
    setDismissed(true);
    try {
      localStorage.setItem(storageKey, "1");
    } catch {
      // ignore
    }
  };

  const handleRestore = () => {
    setDismissed(false);
    try {
      localStorage.removeItem(storageKey);
    } catch {
      // ignore
    }
  };

  if (dismissed) {
    return (
      <div className="flex justify-end">
        <button
          type="button"
          onClick={handleRestore}
          className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-3 py-1 text-[11px] font-medium text-slate-600 shadow-xs transition hover:border-blue-300 hover:text-blue-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300"
        >
          <BookOpen className="h-3 w-3 text-blue-600 dark:text-blue-400" />
          What Am I Looking At?
        </button>
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-blue-200 bg-blue-50/70 px-4 py-3 text-xs dark:border-blue-500/30 dark:bg-blue-500/10">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div className="flex items-start gap-2.5">
          <div className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-blue-600 text-white">
            <Info className="h-3.5 w-3.5" />
          </div>
          <div className="space-y-0.5">
            <p className="font-semibold text-slate-900 dark:text-white">What am I looking at?</p>
            <p className="leading-relaxed text-slate-700 dark:text-slate-300">
              {whatThisAnswers}{" "}
              <span className="font-semibold text-blue-700 dark:text-blue-300">Recommended action:</span>{" "}
              {topAction}
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={handleDismiss}
          className="inline-flex shrink-0 items-center gap-1 self-start rounded-lg border border-blue-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-blue-700 shadow-xs transition hover:bg-blue-50 sm:self-center dark:border-blue-500/40 dark:bg-slate-900 dark:text-blue-300"
        >
          <Check className="h-3 w-3" /> Got it
        </button>
      </div>
    </div>
  );
}

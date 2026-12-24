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
    <div className="rounded-2xl border border-teal-200/80 bg-gradient-to-r from-teal-50/90 via-white to-sky-50/70 px-4 py-3 text-xs shadow-xs dark:border-teal-500/25 dark:from-teal-500/10 dark:via-[#0E1729] dark:to-sky-500/10">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div className="flex items-start gap-2.5">
          <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-teal-500 to-cyan-600 text-white shadow-xs">
            <Info className="h-3.5 w-3.5" />
          </div>
          <div className="space-y-0.5">
            <p className="font-semibold text-slate-900 dark:text-white">What am I looking at?</p>
            <p className="leading-relaxed text-slate-700 dark:text-slate-300">
              {whatThisAnswers}{" "}
              <span className="font-semibold text-teal-700 dark:text-teal-300">Recommended action:</span>{" "}
              {topAction}
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={handleDismiss}
          className="inline-flex shrink-0 items-center gap-1 self-start rounded-full border border-teal-200 bg-white px-3 py-1 text-[11px] font-semibold text-teal-700 shadow-xs transition hover:bg-teal-50 sm:self-center dark:border-teal-500/40 dark:bg-slate-900 dark:text-teal-300"
        >
          <Check className="h-3 w-3" /> Got it
        </button>
      </div>
    </div>
  );
}

import React from 'react';

export function StatusBadge({ status }) {
  const s = String(status || '').toLowerCase();

  if (s.includes('both')) {
    return (
      <span className="inline-flex items-center rounded-full bg-rose-50 px-2.5 py-0.5 text-xs font-semibold text-rose-700 ring-1 ring-inset ring-rose-600/20">
        {status}
      </span>
    );
  }
  if (s.includes('severity')) {
    return (
      <span className="inline-flex items-center rounded-full bg-purple-50 px-2.5 py-0.5 text-xs font-semibold text-purple-700 ring-1 ring-inset ring-purple-600/20">
        Severity Inversion
      </span>
    );
  }
  if (s.includes('ghost')) {
    return (
      <span className="inline-flex items-center rounded-full bg-slate-800 px-2.5 py-0.5 text-xs font-semibold text-white">
        Ghost / Sentinel Rate
      </span>
    );
  }
  if (s.includes('mix-up') || s.includes('apr-drg')) {
    return (
      <span className="inline-flex items-center rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-semibold text-indigo-700 ring-1 ring-inset ring-indigo-600/20">
        Code Mix-up (APR-DRG)
      </span>
    );
  }
  if (s.includes('inflation')) {
    return (
      <span className="inline-flex items-center rounded-full bg-orange-50 px-2.5 py-0.5 text-xs font-semibold text-orange-800 ring-1 ring-inset ring-orange-600/20">
        Charge Inflation
      </span>
    );
  }
  if (s.includes('iqr') || s.includes('isolation')) {
    return (
      <span className="inline-flex items-center rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-semibold text-amber-800 ring-1 ring-inset ring-amber-600/20">
        {status}
      </span>
    );
  }
  if (s.includes('normal')) {
    return (
      <span className="inline-flex items-center rounded-full bg-teal-50 px-2.5 py-0.5 text-xs font-semibold text-teal-700 ring-1 ring-inset ring-teal-600/20">
        Normal
      </span>
    );
  }
  if (s.includes('insufficient')) {
    return (
      <span className="inline-flex items-center rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-600 ring-1 ring-inset ring-slate-500/20">
        Insufficient Peers
      </span>
    );
  }
  return (
    <span className="inline-flex items-center rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
      {status || 'Unknown'}
    </span>
  );
}

export function PriorityBadge({ tier }) {
  const t = String(tier || 'Info').toLowerCase();
  if (t === 'high') {
    return (
      <span className="inline-flex items-center rounded-full bg-rose-100 px-2 py-0.5 text-[11px] font-bold text-rose-800">
        High
      </span>
    );
  }
  if (t === 'medium') {
    return (
      <span className="inline-flex items-center rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-bold text-amber-800">
        Medium
      </span>
    );
  }
  if (t === 'low') {
    return (
      <span className="inline-flex items-center rounded-full bg-sky-100 px-2 py-0.5 text-[11px] font-semibold text-sky-800">
        Low
      </span>
    );
  }
  return (
    <span className="inline-flex items-center rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-500">
      Info
    </span>
  );
}

export function DispositionBadge({ status }) {
  const s = String(status || 'Unreviewed').toLowerCase();
  if (s === 'confirmed lead') {
    return (
      <span className="inline-flex items-center rounded-full bg-rose-600 px-2 py-0.5 text-[11px] font-semibold text-white">
        Confirmed Lead
      </span>
    );
  }
  if (s === 'false positive') {
    return (
      <span className="inline-flex items-center rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-800">
        False Positive
      </span>
    );
  }
  if (s === 'under review') {
    return (
      <span className="inline-flex items-center rounded-full bg-indigo-100 px-2 py-0.5 text-[11px] font-semibold text-indigo-800">
        Under Review
      </span>
    );
  }
  return (
    <span className="inline-flex items-center rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
      Unreviewed
    </span>
  );
}

import React from 'react';

export function StatCard({ title, value, subtitle, icon: Icon, accent = 'navy' }) {
  const accentClasses = {
    navy: 'bg-navy-900/5 text-navy-900 border-navy-900/10',
    teal: 'bg-teal-50 text-teal-700 border-teal-200',
    rose: 'bg-rose-50 text-rose-700 border-rose-200',
    amber: 'bg-amber-50 text-amber-700 border-amber-200',
    slate: 'bg-slate-100 text-slate-700 border-slate-200',
  };

  return (
    <div className="card p-5 flex items-start justify-between gap-4 hover:border-slate-300 transition-colors">
      <div className="min-w-0">
        <p className="text-xs font-semibold uppercase tracking-wide text-slate-500 truncate">
          {title}
        </p>
        <p className="mt-2 text-2xl font-bold tracking-tight text-navy-900">{value}</p>
        {subtitle && <p className="mt-1 text-xs text-slate-500">{subtitle}</p>}
      </div>
      {Icon && (
        <div className={`shrink-0 rounded-lg border p-2.5 ${accentClasses[accent] || accentClasses.navy}`}>
          <Icon className="h-5 w-5" />
        </div>
      )}
    </div>
  );
}

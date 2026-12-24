import React from 'react';
import { Loader2, AlertCircle, Database } from 'lucide-react';

export function LoadingState({ message = 'Loading analytics from backend...' }) {
  return (
    <div className="card p-12 flex flex-col items-center justify-center text-center">
      <Loader2 className="h-8 w-8 text-teal-600 animate-spin" />
      <p className="mt-3 text-sm font-medium text-slate-600">{message}</p>
    </div>
  );
}

export function ErrorState({ message, onRetry }) {
  return (
    <div className="card p-8 border-rose-200 bg-rose-50/40 flex flex-col items-center justify-center text-center">
      <AlertCircle className="h-8 w-8 text-rose-600" />
      <p className="mt-3 text-sm font-semibold text-rose-800">Unable to load data</p>
      <p className="mt-1 text-xs text-rose-700 max-w-lg">{message}</p>
      {onRetry && (
        <button
          onClick={onRetry}
          className="mt-4 rounded-lg bg-rose-600 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-700 transition-colors"
        >
          Retry
        </button>
      )}
    </div>
  );
}

export function EmptyState({ title, description, actionLabel, onAction }) {
  return (
    <div className="card p-12 flex flex-col items-center justify-center text-center">
      <div className="rounded-full bg-slate-100 p-3 text-slate-500">
        <Database className="h-6 w-6" />
      </div>
      <h3 className="mt-4 text-base font-semibold text-navy-900">{title}</h3>
      <p className="mt-1 text-sm text-slate-500 max-w-md">{description}</p>
      {actionLabel && onAction && (
        <button
          onClick={onAction}
          className="mt-5 rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white hover:bg-teal-700 transition-colors"
        >
          {actionLabel}
        </button>
      )}
    </div>
  );
}

import React, { useState } from 'react';
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Database,
  Eye,
  EyeOff,
  ExternalLink,
  FileDown,
  LayoutDashboard,
  Menu,
  RefreshCw,
  ShieldCheck,
  Upload,
  X,
} from 'lucide-react';

const NAV_ITEMS = [
  { id: 'dashboard', label: 'Dashboard Overview', icon: LayoutDashboard },
  { id: 'upload', label: 'Data Upload', icon: Upload },
  { id: 'benchmark', label: 'Price Benchmarking', icon: BarChart3 },
  { id: 'anomalies', label: 'Anomaly Detection', icon: AlertTriangle },
  { id: 'cmsdb', label: 'CMS Database', icon: Database },
  { id: 'reports', label: 'Audit Reports', icon: FileDown },
];

export function Layout({
  activePage,
  onNavigate,
  datasets,
  activeDatasetId,
  onSelectDataset,
  anonymize,
  onToggleAnonymize,
  onRefresh,
  children,
}) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const currentDataset = datasets.find((d) => d.id === activeDatasetId) || datasets[0] || null;

  return (
    <div className="min-h-screen flex bg-slate-50">
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-30 bg-navy-950/50 lg:hidden"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      <aside
        className={`fixed inset-y-0 left-0 z-40 w-64 bg-navy-900 text-slate-100 flex flex-col transform transition-transform duration-200 lg:static lg:translate-x-0 ${
          sidebarOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="flex items-center justify-between px-5 py-5 border-b border-white/10">
          <div className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-lg bg-teal-500/20 border border-teal-400/30 flex items-center justify-center">
              <Activity className="h-5 w-5 text-teal-400" />
            </div>
            <div>
              <h1 className="text-base font-bold tracking-tight text-white">MediRate AI</h1>
              <p className="text-[11px] text-teal-300/90 font-medium">PS2 · Top-DRG Audit</p>
            </div>
          </div>
          <button
            className="lg:hidden text-slate-300 hover:text-white"
            onClick={() => setSidebarOpen(false)}
            aria-label="Close navigation"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <nav className="flex-1 px-3 py-4 space-y-1 overflow-y-auto">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = activePage === item.id;
            return (
              <button
                key={item.id}
                onClick={() => {
                  onNavigate(item.id);
                  setSidebarOpen(false);
                }}
                className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors ${
                  isActive
                    ? 'bg-teal-600 text-white shadow-sm'
                    : 'text-slate-300 hover:bg-white/10 hover:text-white'
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>

        <div className="p-4 border-t border-white/10 space-y-3">
          <div className="rounded-lg bg-navy-800/80 border border-white/10 p-3">
            <div className="flex items-center gap-2 text-xs font-semibold text-teal-300">
              <ShieldCheck className="h-4 w-4 shrink-0" />
              <span>Audit Guardrail</span>
            </div>
            <p className="mt-1.5 text-[11px] leading-relaxed text-slate-300">
              Anomalies flag leads for manual review. They are{' '}
              <strong className="text-white">not</strong> proven overpayments or fraud.
            </p>
          </div>
          <a
            href="/docs"
            target="_blank"
            rel="noreferrer"
            className="flex items-center justify-between px-3 py-2 rounded-lg text-xs font-medium text-slate-300 hover:bg-white/10 hover:text-white transition-colors"
          >
            <span>FastAPI Swagger Docs</span>
            <ExternalLink className="h-3.5 w-3.5" />
          </a>
        </div>
      </aside>

      <div className="flex-1 flex flex-col min-w-0">
        <header className="sticky top-0 z-20 bg-white border-b border-slate-200 px-4 sm:px-6 py-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-3 min-w-0">
              <button
                className="lg:hidden p-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50"
                onClick={() => setSidebarOpen(true)}
                aria-label="Open navigation"
              >
                <Menu className="h-5 w-5" />
              </button>
              <div className="min-w-0">
                <h2 className="text-lg font-semibold text-navy-900 truncate">
                  {NAV_ITEMS.find((n) => n.id === activePage)?.label || 'MediRate AI'}
                </h2>
                <p className="text-xs text-slate-500 truncate">
                  Payment Anomalies in Hospital MRFs — Top MS-DRGs, $/Case Normalization &amp; Medicare Benchmarking
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                onClick={onToggleAnonymize}
                className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition-colors ${
                  anonymize
                    ? 'border-teal-600 bg-teal-50 text-teal-800'
                    : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                }`}
                title="Anonymize hospital names for public presentations"
              >
                {anonymize ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                <span>{anonymize ? 'Anonymized' : 'Anonymize'}</span>
              </button>

              {datasets.length > 0 && (
                <select
                  id="dataset-selector"
                  value={activeDatasetId || ''}
                  onChange={(e) => onSelectDataset(Number(e.target.value))}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 focus:border-teal-600 focus:outline-none max-w-[230px]"
                >
                  {datasets.map((ds) => (
                    <option key={ds.id} value={ds.id}>
                      #{ds.id} {ds.filename} ({ds.valid_row_count || ds.raw_row_count} rows)
                      {ds.is_synthetic ? ' [SYNTHETIC]' : ''}
                    </option>
                  ))}
                </select>
              )}

              <button
                onClick={onRefresh}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 transition-colors"
                title="Refresh active data"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Refresh</span>
              </button>
            </div>
          </div>

          {currentDataset && !currentDataset.is_synthetic && currentDataset.data_source === 'cms_medicare_inpatient' && (
            <div className="mt-2.5 rounded-lg bg-teal-50 border border-teal-200 px-3 py-1.5 flex items-center justify-between gap-2 text-xs text-teal-900">
              <div className="flex items-center gap-2 min-w-0">
                <ShieldCheck className="h-3.5 w-3.5 text-teal-600 shrink-0" />
                <span className="truncate">
                  <strong>Real Public CMS Data (SQLite DB):</strong> <code>{currentDataset.filename}</code>{' '}
                  — official Medicare Inpatient hospital charges &amp; payments (note: archive snapshot unless updated).
                </span>
              </div>
              {anonymize && (
                <span className="shrink-0 rounded bg-teal-600 px-2 py-0.5 text-[10px] font-bold text-white uppercase">
                  Presentation Mode
                </span>
              )}
            </div>
          )}

          {currentDataset?.is_synthetic && (
            <div className="mt-2.5 rounded-lg bg-amber-50 border border-amber-200 px-3 py-1.5 flex items-center justify-between gap-2 text-xs text-amber-900">
              <div className="flex items-center gap-2 min-w-0">
                <AlertTriangle className="h-3.5 w-3.5 text-amber-600 shrink-0" />
                <span className="truncate">
                  <strong>Synthetic Demonstration Data:</strong> <code>{currentDataset.filename}</code>{' '}
                  (schema: <code>{currentDataset.schema_version}</code>) — not actual hospital charges.
                </span>
              </div>
              {anonymize && (
                <span className="shrink-0 rounded bg-teal-600 px-2 py-0.5 text-[10px] font-bold text-white uppercase">
                  Presentation Mode
                </span>
              )}
            </div>
          )}
        </header>

        <main className="flex-1 p-4 sm:p-6 max-w-[1440px] w-full mx-auto space-y-6">
          {children}
        </main>
      </div>
    </div>
  );
}

import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Database,
  Globe,
  Loader2,
  Play,
  RefreshCw,
  Upload,
} from 'lucide-react';
import { MediRateAPI, extractErrorMessage } from '../services/api';
import { formatDateTime, formatNumber } from '../utils/format';

export function CmsDatabasePage({ onDataChanged, onNavigate }) {
  const [status, setStatus] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  const [selectedTable, setSelectedTable] = useState('cms_drg_weights');
  const [syncUrl, setSyncUrl] = useState('');
  const [dataYear, setDataYear] = useState('FY2025');
  const [filterStates, setFilterStates] = useState('CA,TX');
  const [filterDrgs, setFilterDrgs] = useState('064,065,066,291,292,293,469,470,871,872');
  const [file, setFile] = useState(null);

  const loadStatus = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const res = await MediRateAPI.getCmsStatus();
      setStatus(res);
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadStatus();
  }, [loadStatus]);

  const handleImportFile = async () => {
    if (!file) {
      setError('Select a real CMS CSV file first.');
      return;
    }
    setBusy('upload');
    setError('');
    setMessage('');
    try {
      const res = await MediRateAPI.importCmsCsv(selectedTable, file, {
        dataYear,
        filterStates: selectedTable === 'cms_medicare_inpatient' ? filterStates : '',
        filterDrgs: selectedTable === 'cms_medicare_inpatient' ? filterDrgs : '',
      });
      setMessage(res.message);
      setFile(null);
      await loadStatus();
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setBusy('');
    }
  };

  const handleSyncUrl = async () => {
    if (!syncUrl.trim()) {
      setError('Enter a direct public CSV URL to sync.');
      return;
    }
    setBusy('sync');
    setError('');
    setMessage('');
    try {
      const res = await MediRateAPI.syncCmsUrl({
        table_name: selectedTable,
        url: syncUrl.trim(),
        data_year: dataYear,
      });
      setMessage(res.message);
      await loadStatus();
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setBusy('');
    }
  };

  const handleAnalyzeRealCms = async () => {
    setBusy('analyze');
    setError('');
    setMessage('');
    try {
      const res = await MediRateAPI.loadRealCmsDataset({
        states: filterStates.split(',').map((s) => s.trim()).filter(Boolean),
        drg_codes: filterDrgs.split(',').map((s) => s.trim()).filter(Boolean),
      });
      setMessage(res.message);
      onDataChanged(res.dataset_id);
      onNavigate('dashboard');
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setBusy('');
    }
  };

  const t = status?.tables || {};
  const drg = t.cms_drg_weights || {};
  const hosp = t.cms_hospital_info || {};
  const inpat = t.cms_medicare_inpatient || {};

  return (
    <div className="space-y-6">
      <div className="card p-5 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold text-navy-900">
            Real CMS SQLite Reference Database
          </h3>
          <p className="text-xs text-slate-500 mt-0.5">
            All MS-DRG weights, hospital CCN metadata, and real Medicare inpatient payment benchmarks are queried directly from SQLite. Replace bundled snapshots anytime with official CMS CSV files.
          </p>
        </div>
        <button
          onClick={loadStatus}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          <span>Refresh DB Status</span>
        </button>
      </div>

      {/* Table Status Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {[
          {
            title: 'cms_drg_weights (IPPS Table 5)',
            info: drg,
            detail: `${formatNumber(drg.real_rows || 0)} real · ${formatNumber(drg.reference_sample_rows || 0)} bundled snapshot`,
          },
          {
            title: 'cms_hospital_info (General Info)',
            info: hosp,
            detail: `${formatNumber(hosp.real_rows || 0)} real · ${formatNumber(hosp.reference_sample_rows || 0)} snapshot · ${(hosp.states || []).length} state(s)`,
          },
          {
            title: 'cms_medicare_inpatient (Real DRG Paid)',
            info: inpat,
            detail: `${formatNumber(inpat.distinct_hospitals || 0)} hospitals · ${formatNumber(inpat.distinct_drgs || 0)} DRGs`,
          },
        ].map((item) => (
          <div key={item.title} className="card p-5 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 min-w-0">
                <Database className="h-4 w-4 text-teal-600 shrink-0" />
                <span className="text-xs font-mono font-semibold text-navy-900 truncate">
                  {item.title}
                </span>
              </div>
              <span
                className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                  item.info.using_real_data
                    ? 'bg-teal-100 text-teal-800'
                    : 'bg-amber-100 text-amber-800'
                }`}
              >
                {item.info.using_real_data ? 'Real Data' : 'Snapshot / Empty'}
              </span>
            </div>
            <p className="text-2xl font-bold text-navy-900">
              {formatNumber(item.info.total_rows || 0)} rows
            </p>
            <p className="text-xs text-slate-500">{item.detail}</p>
          </div>
        ))}
      </div>

      {/* Importer Panel */}
      <div className="card p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h4 className="text-sm font-semibold text-navy-900">
              Import Real Public CMS Data Into SQLite
            </h4>
            <p className="text-xs text-slate-500">
              Upload downloaded official CMS CSV files (IPPS Table 5, Hospital General Info, or Medicare Inpatient Provider &amp; Service) or pull from a direct public CSV URL.
            </p>
          </div>
          <button
            onClick={handleAnalyzeRealCms}
            disabled={!inpat.using_real_data || Boolean(busy)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-navy-900 px-4 py-2 text-xs font-semibold text-white hover:bg-navy-800 disabled:opacity-50"
          >
            {busy === 'analyze' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
            <span>Analyze Real Medicare DB as Dataset</span>
          </button>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          <div>
            <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">
              Target SQLite Table
            </label>
            <select
              value={selectedTable}
              onChange={(e) => setSelectedTable(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs bg-white focus:border-teal-600 focus:outline-none"
            >
              <option value="cms_drg_weights">CMS IPPS Table 5 (DRG Weights)</option>
              <option value="cms_hospital_info">CMS Hospital General Information</option>
              <option value="cms_medicare_inpatient">CMS Medicare Inpatient Provider &amp; Service</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">
              Fiscal / Data Year
            </label>
            <input
              type="text"
              value={dataYear}
              onChange={(e) => setDataYear(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs focus:border-teal-600 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">
              Filter States (optional)
            </label>
            <input
              type="text"
              value={filterStates}
              onChange={(e) => setFilterStates(e.target.value)}
              placeholder="CA,TX"
              className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs focus:border-teal-600 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">
              Filter MS-DRGs (optional)
            </label>
            <input
              type="text"
              value={filterDrgs}
              onChange={(e) => setFilterDrgs(e.target.value)}
              placeholder="064,065,066,291,470,871"
              className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs focus:border-teal-600 focus:outline-none"
            />
          </div>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 pt-2 border-t border-slate-100">
          <div className="space-y-2.5">
            <label className="block text-xs font-semibold text-navy-900">
              Option A — Upload CMS CSV File
            </label>
            <div className="flex items-center gap-2">
              <input
                type="file"
                accept=".csv"
                onChange={(e) => setFile(e.target.files?.[0] || null)}
                className="flex-1 text-xs file:mr-3 file:rounded-lg file:border-0 file:bg-slate-100 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-navy-900 hover:file:bg-slate-200"
              />
              <button
                onClick={handleImportFile}
                disabled={!file || Boolean(busy)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-teal-600 px-4 py-2 text-xs font-semibold text-white hover:bg-teal-700 disabled:opacity-50"
              >
                {busy === 'upload' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
                <span>Import CSV</span>
              </button>
            </div>
          </div>

          <div className="space-y-2.5">
            <label className="block text-xs font-semibold text-navy-900">
              Option B — Sync From Public CSV URL
            </label>
            <div className="flex items-center gap-2">
              <input
                type="url"
                value={syncUrl}
                onChange={(e) => setSyncUrl(e.target.value)}
                placeholder="https://.../Hospital_General_Information.csv"
                className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs focus:border-teal-600 focus:outline-none"
              />
              <button
                onClick={handleSyncUrl}
                disabled={!syncUrl.trim() || Boolean(busy)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-navy-900 px-4 py-2 text-xs font-semibold text-white hover:bg-navy-800 disabled:opacity-50"
              >
                {busy === 'sync' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Globe className="h-3.5 w-3.5" />}
                <span>Sync URL</span>
              </button>
            </div>
          </div>
        </div>

        {error && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 flex items-start gap-2.5 text-xs text-rose-800">
            <AlertCircle className="h-4 w-4 text-rose-600 shrink-0 mt-0.5" />
            <span>{error}</span>
          </div>
        )}
        {message && (
          <div className="rounded-lg border border-teal-200 bg-teal-50 px-4 py-3 flex items-start gap-2.5 text-xs text-teal-900">
            <CheckCircle2 className="h-4 w-4 text-teal-600 shrink-0 mt-0.5" />
            <span>{message}</span>
          </div>
        )}
      </div>

      {/* Sync Audit Log */}
      <div className="card overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200">
          <h4 className="text-sm font-semibold text-navy-900">CMS Import &amp; Sync Audit Log</h4>
        </div>
        {(status?.sync_log || []).length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500">No sync events recorded yet.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full">
              <thead>
                <tr>
                  <th className="table-header-cell">Timestamp</th>
                  <th className="table-header-cell">Table</th>
                  <th className="table-header-cell">Source</th>
                  <th className="table-header-cell text-right">Rows</th>
                  <th className="table-header-cell">Status</th>
                  <th className="table-header-cell">Message</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {status.sync_log.map((log) => (
                  <tr key={log.id} className="hover:bg-slate-50/70">
                    <td className="table-cell text-xs whitespace-nowrap">{formatDateTime(log.created_at)}</td>
                    <td className="table-cell text-xs font-mono">{log.table_name}</td>
                    <td className="table-cell text-xs max-w-[200px] truncate" title={log.source_label}>
                      {log.source_label}
                    </td>
                    <td className="table-cell text-right text-xs font-semibold">
                      {formatNumber(log.rows_imported)}
                    </td>
                    <td className="table-cell text-xs">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                          log.status === 'ok'
                            ? 'bg-teal-100 text-teal-800'
                            : log.status === 'blocked'
                            ? 'bg-amber-100 text-amber-800'
                            : 'bg-rose-100 text-rose-800'
                        }`}
                      >
                        {log.status}
                      </span>
                    </td>
                    <td className="table-cell text-xs text-slate-600">{log.message}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

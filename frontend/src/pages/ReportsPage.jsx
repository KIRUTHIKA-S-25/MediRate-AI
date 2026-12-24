import React, { useCallback, useEffect, useRef, useState } from 'react';
import { EyeOff, FileDown, FileSpreadsheet, ShieldCheck } from 'lucide-react';
import { MediRateAPI, extractErrorMessage } from '../services/api';
import { StatusBadge } from '../components/StatusBadge';
import { EmptyState, ErrorState, LoadingState } from '../components/EmptyState';
import { formatCurrency, formatPercent } from '../utils/format';

export function ReportsPage({ datasetId, anonymize, refreshKey, onNavigate }) {
  const [data, setData] = useState(null);
  const [anomaliesOnly, setAnomaliesOnly] = useState(true);
  const [hospitalName, setHospitalName] = useState('');
  const [procedureCode, setProcedureCode] = useState('');
  const [priority, setPriority] = useState('');
  const [disposition, setDisposition] = useState('');
  const prevDatasetIdRef = useRef(datasetId);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const loadPreview = useCallback(async () => {
    const datasetChanged = prevDatasetIdRef.current !== datasetId;
    if (datasetChanged) {
      prevDatasetIdRef.current = datasetId;
      setHospitalName('');
      setProcedureCode('');
      setPriority('');
      setDisposition('');
    }
    const activeHospital = datasetChanged ? '' : hospitalName;
    const activeProc = datasetChanged ? '' : procedureCode;
    const activePrio = datasetChanged ? '' : priority;
    const activeDisp = datasetChanged ? '' : disposition;
    setLoading(true);
    setError('');
    try {
      const params = { anomalies_only: anomaliesOnly, anonymize };
      if (datasetId) params.dataset_id = datasetId;
      if (activeHospital) params.hospital_name = activeHospital;
      if (activeProc) params.procedure_code = activeProc;
      if (activePrio) params.priority = activePrio;
      if (activeDisp) params.disposition = activeDisp;
      const res = await MediRateAPI.getAnomalies(params);
      setData(res);
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [datasetId, anonymize, anomaliesOnly, hospitalName, procedureCode, priority, disposition]);

  useEffect(() => {
    loadPreview();
  }, [datasetId, anonymize, refreshKey, anomaliesOnly, hospitalName, procedureCode, priority, disposition, loadPreview]);

  if (loading && !data) return <LoadingState message="Preparing PS2 audit report preview..." />;
  if (error) return <ErrorState message={error} onRetry={loadPreview} />;
  if (!data?.dataset_id) {
    return (
      <EmptyState
        title="No audit report data available"
        description="Upload and analyze a Hospital MRF file before generating downloadable CSV audit reports."
        actionLabel="Go to Data Upload"
        onAction={() => onNavigate('upload')}
      />
    );
  }

  const opts = data.filter_options || { hospitals: [], procedures: [] };
  const records = data.records || [];

  const downloadUrl = MediRateAPI.getReportDownloadUrl({
    dataset_id: datasetId || data.dataset_id,
    anomalies_only: anomaliesOnly,
    hospital_name: hospitalName,
    procedure_code: procedureCode,
    priority,
    disposition,
    anonymize,
  });

  return (
    <div className="space-y-6">
      <div className="card p-6">
        <div className="flex flex-wrap items-start justify-between gap-4 mb-5">
          <div>
            <h3 className="text-base font-semibold text-navy-900">
              Export PS2 Audit Report (CSV)
            </h3>
            <p className="text-xs text-slate-500 mt-1">
              Exports methodology conversion formulas, 2026 allowed-amount fields, estimated Medicare %, IQR/IF metrics, severity inversions, ghost/mix-up flags, root-cause hypotheses, and disclaimers.
            </p>
          </div>
          <a
            href={downloadUrl}
            className="inline-flex items-center gap-2 rounded-lg bg-teal-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-teal-700 transition-colors"
          >
            <FileDown className="h-4 w-4" />
            <span>Download CSV ({records.length} rows)</span>
          </a>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 pt-4 border-t border-slate-100">
          <div>
            <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">
              Report Scope
            </label>
            <select
              value={anomaliesOnly ? 'flagged' : 'all'}
              onChange={(e) => setAnomaliesOnly(e.target.value === 'flagged')}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs bg-white focus:border-teal-600 focus:outline-none"
            >
              <option value="flagged">Review Leads Only</option>
              <option value="all">Full Evaluated Dataset</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">
              Priority Tier
            </label>
            <select
              value={priority}
              onChange={(e) => setPriority(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs bg-white focus:border-teal-600 focus:outline-none"
            >
              <option value="">All Priorities</option>
              <option value="High">High</option>
              <option value="Medium">Medium</option>
              <option value="Low">Low</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">
              Disposition
            </label>
            <select
              value={disposition}
              onChange={(e) => setDisposition(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs bg-white focus:border-teal-600 focus:outline-none"
            >
              <option value="">All Dispositions</option>
              <option value="Confirmed Lead">Confirmed Lead</option>
              <option value="Under Review">Under Review</option>
              <option value="False Positive">False Positive</option>
              <option value="Unreviewed">Unreviewed</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">
              Filter Hospital
            </label>
            <select
              value={hospitalName}
              onChange={(e) => setHospitalName(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs bg-white focus:border-teal-600 focus:outline-none"
            >
              <option value="">All Hospitals</option>
              {opts.hospitals.map((h) => (
                <option key={h} value={h}>
                  {h}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold uppercase text-slate-500 mb-1">
              Filter DRG / Procedure
            </label>
            <select
              value={procedureCode}
              onChange={(e) => setProcedureCode(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs bg-white focus:border-teal-600 focus:outline-none"
            >
              <option value="">All Codes</option>
              {opts.procedures.map((p) => (
                <option key={p.code} value={p.code}>
                  {p.code} — {p.name}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-teal-600 shrink-0" />
            <span>
              Includes explicit <code>audit_disclaimer</code> column noting flagged rows are leads for review only.
            </span>
          </div>
          {anonymize && (
            <span className="inline-flex items-center gap-1 rounded-full bg-teal-50 border border-teal-200 px-2.5 py-0.5 text-[11px] font-semibold text-teal-800">
              <EyeOff className="h-3 w-3" />
              Hospital Names Anonymized
            </span>
          )}
        </div>
      </div>

      <div className="card overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center gap-2">
          <FileSpreadsheet className="h-4 w-4 text-teal-600" />
          <h3 className="text-sm font-semibold text-navy-900">
            Report Preview ({records.length} rows)
          </h3>
        </div>

        {records.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            No records match the selected export filters.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full">
              <thead>
                <tr>
                  <th className="table-header-cell">Hospital</th>
                  <th className="table-header-cell">DRG / Payer</th>
                  <th className="table-header-cell text-right">$/Case</th>
                  <th className="table-header-cell text-right">% Med.</th>
                  <th className="table-header-cell text-right">Dev %</th>
                  <th className="table-header-cell">Result</th>
                  <th className="table-header-cell">Root-Cause Hypothesis</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {records.map((r) => (
                  <tr key={r.id} className="hover:bg-slate-50/70">
                    <td className="table-cell font-medium text-navy-900 whitespace-nowrap">
                      {r.hospital_name}
                    </td>
                    <td className="table-cell whitespace-nowrap text-xs">
                      <span className="font-mono bg-slate-100 px-1.5 py-0.5 rounded mr-1">
                        {r.procedure_code}
                      </span>
                      {r.payer_name}
                    </td>
                    <td className="table-cell text-right font-semibold text-navy-900 whitespace-nowrap">
                      {formatCurrency(r.negotiated_rate, r.currency)}
                    </td>
                    <td className="table-cell text-right whitespace-nowrap text-xs">
                      {r.pct_of_medicare ? `${r.pct_of_medicare}%` : '—'}
                    </td>
                    <td className="table-cell text-right font-semibold whitespace-nowrap">
                      {r.deviation_pct !== null ? formatPercent(r.deviation_pct) : '—'}
                    </td>
                    <td className="table-cell whitespace-nowrap">
                      <StatusBadge status={r.combined_status} />
                    </td>
                    <td className="table-cell text-xs text-slate-600 max-w-md">
                      {r.root_cause_hypothesis || r.explanation_text}
                    </td>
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

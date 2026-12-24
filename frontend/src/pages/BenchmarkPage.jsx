import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Filter, ShieldCheck } from 'lucide-react';
import { MediRateAPI, extractErrorMessage } from '../services/api';
import { BenchmarkBoundsChart, PaidVsNegotiatedChart, SeverityLadderChart } from '../charts/DashboardCharts';
import { StatusBadge } from '../components/StatusBadge';
import { EmptyState, ErrorState, LoadingState } from '../components/EmptyState';
import { formatCurrency, formatPercent } from '../utils/format';

const EMPTY_FILTERS = {
  procedure_code: '',
  payer_name: '',
  billing_class: '',
  service_setting: '',
  currency: '',
  comparable_only: true,
  peer_adjust: false,
};

export function BenchmarkPage({ datasetId, anonymize, refreshKey, onNavigate }) {
  const [data, setData] = useState(null);
  const [ps2Charts, setPs2Charts] = useState(null);
  const [ladderFamily, setLadderFamily] = useState('');
  const [gapCode, setGapCode] = useState('');
  const [filters, setFilters] = useState(EMPTY_FILTERS);
  const autoSelectedForDatasetRef = useRef(null);
  const prevDatasetIdRef = useRef(datasetId);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const loadBenchmarks = useCallback(async () => {
    const datasetChanged = prevDatasetIdRef.current !== datasetId;
    if (datasetChanged) {
      prevDatasetIdRef.current = datasetId;
      autoSelectedForDatasetRef.current = null;
    }

    const activeFilters = datasetChanged ? EMPTY_FILTERS : filters;
    setLoading(true);
    setError('');
    try {
      const params = {
        comparable_only: activeFilters.comparable_only,
        peer_adjust: activeFilters.peer_adjust,
        anonymize,
      };
      if (datasetId) params.dataset_id = datasetId;
      if (activeFilters.procedure_code) params.procedure_code = activeFilters.procedure_code;
      if (activeFilters.payer_name) params.payer_name = activeFilters.payer_name;
      if (activeFilters.billing_class) params.billing_class = activeFilters.billing_class;
      if (activeFilters.service_setting) params.service_setting = activeFilters.service_setting;
      if (activeFilters.currency) params.currency = activeFilters.currency;

      const res = await MediRateAPI.getBenchmark(params);
      setData(res);

      if (
        res?.dataset_id &&
        autoSelectedForDatasetRef.current !== res.dataset_id &&
        res?.groups?.length > 0
      ) {
        autoSelectedForDatasetRef.current = res.dataset_id;
        const first =
          res.groups.find((g) => g.procedure_code === '871') ||
          res.groups.find((g) => g.procedure_code === '470') ||
          res.groups.find((g) => g.procedure_code === '70553') ||
          res.groups[0];
        setFilters({
          procedure_code: first.procedure_code,
          payer_name: first.payer_name,
          billing_class: activeFilters.peer_adjust ? '' : first.billing_class,
          service_setting: activeFilters.peer_adjust ? '' : first.service_setting,
          currency: first.currency,
          comparable_only: true,
          peer_adjust: activeFilters.peer_adjust,
        });
      } else if (datasetChanged) {
        setFilters(EMPTY_FILTERS);
      }
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [datasetId, anonymize, filters]);

  useEffect(() => {
    loadBenchmarks();
  }, [datasetId, anonymize, refreshKey, filters, loadBenchmarks]);

  useEffect(() => {
    if (!datasetId) return;
    let active = true;
    const params = { anonymize, dataset_id: datasetId };
    if (ladderFamily) params.drg_family = ladderFamily;
    if (gapCode) params.procedure_code = gapCode;
    MediRateAPI.getPs2Charts(params)
      .then((res) => {
        if (!active) return;
        setPs2Charts(res);
        if (!ladderFamily && res?.selected_family) setLadderFamily(res.selected_family);
        if (!gapCode && res?.selected_code) setGapCode(res.selected_code);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [datasetId, anonymize, refreshKey, ladderFamily, gapCode]);

  if (loading && !data) return <LoadingState message="Computing comparable-group & Medicare benchmarks..." />;
  if (error) return <ErrorState message={error} onRetry={loadBenchmarks} />;
  if (!data?.dataset_id) {
    return (
      <EmptyState
        title="No pricing data available for benchmarking"
        description="Upload a Hospital MRF file or load the PS2 Top-DRG demo dataset first."
        actionLabel="Go to Data Upload"
        onAction={() => onNavigate('upload')}
      />
    );
  }

  const opts = data.filter_options || {
    procedures: [],
    payers: [],
    billing_classes: [],
    service_settings: [],
    currencies: [],
  };
  const singleGroup = data.groups?.length === 1 ? data.groups[0] : null;
  const activeRecords = data.records || [];

  return (
    <div className="space-y-6">
      <div className="card p-5">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
          <div className="flex items-center gap-2">
            <Filter className="h-4 w-4 text-teal-600" />
            <h3 className="text-sm font-semibold text-navy-900">
              Comparability &amp; Fair Peer-Adjustment Controls
            </h3>
          </div>
          <div className="flex flex-wrap items-center gap-4">
            <label className="inline-flex items-center gap-2 text-xs font-medium text-navy-900 cursor-pointer">
              <input
                type="checkbox"
                checked={filters.peer_adjust}
                onChange={(e) => setFilters((f) => ({ ...f, peer_adjust: e.target.checked }))}
                className="rounded border-slate-300 text-teal-600 focus:ring-teal-500"
              />
              <span>Peer-Adjusted (Region + Teaching)</span>
            </label>
            <label className="inline-flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={filters.comparable_only}
                onChange={(e) => setFilters((f) => ({ ...f, comparable_only: e.target.checked }))}
                className="rounded border-slate-300 text-teal-600 focus:ring-teal-500"
              />
              <span>Comparable groups only</span>
            </label>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
          <div>
            <label className="block text-[11px] font-semibold text-slate-500 uppercase mb-1">
              MS-DRG / Procedure
            </label>
            <select
              value={filters.procedure_code}
              onChange={(e) => setFilters((f) => ({ ...f, procedure_code: e.target.value }))}
              className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs bg-white focus:border-teal-600 focus:outline-none"
            >
              <option value="">All Codes</option>
              {opts.procedures.map((p) => (
                <option key={p.code} value={p.code}>
                  {p.code} — {p.name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-500 uppercase mb-1">Payer</label>
            <select
              value={filters.payer_name}
              onChange={(e) => setFilters((f) => ({ ...f, payer_name: e.target.value }))}
              className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs bg-white focus:border-teal-600 focus:outline-none"
            >
              <option value="">All Payers</option>
              {opts.payers.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-500 uppercase mb-1">
              Billing Class
            </label>
            <select
              value={filters.billing_class}
              onChange={(e) => setFilters((f) => ({ ...f, billing_class: e.target.value }))}
              className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs bg-white focus:border-teal-600 focus:outline-none"
            >
              <option value="">All Classes</option>
              {opts.billing_classes.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-500 uppercase mb-1">
              Service Setting
            </label>
            <select
              value={filters.service_setting}
              onChange={(e) => setFilters((f) => ({ ...f, service_setting: e.target.value }))}
              className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs bg-white focus:border-teal-600 focus:outline-none"
            >
              <option value="">All Settings</option>
              {opts.service_settings.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-500 uppercase mb-1">
              Currency
            </label>
            <select
              value={filters.currency}
              onChange={(e) => setFilters((f) => ({ ...f, currency: e.target.value }))}
              className="w-full rounded-lg border border-slate-300 px-2.5 py-2 text-xs bg-white focus:border-teal-600 focus:outline-none"
            >
              <option value="">All Currencies</option>
              {opts.currencies.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="mt-3 flex items-center gap-1.5 text-[11px] text-slate-500">
          <ShieldCheck className="h-3.5 w-3.5 text-teal-600 shrink-0" />
          <span>
            Ghost rates &amp; APR-DRG mix-ups are excluded from peer medians. Toggle{' '}
            <strong>Peer-Adjusted</strong> to group by region + teaching status.
          </span>
        </div>
      </div>

      {singleGroup && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
            {[
              { label: 'Peer Count', val: `${singleGroup.record_count} hospitals` },
              { label: 'Peer Median', val: formatCurrency(singleGroup.median_rate, singleGroup.currency) },
              {
                label: 'Est. Medicare',
                val: singleGroup.medicare_expected_median
                  ? formatCurrency(singleGroup.medicare_expected_median, singleGroup.currency)
                  : '—',
              },
              {
                label: '% of Medicare',
                val: singleGroup.median_pct_of_medicare
                  ? `${singleGroup.median_pct_of_medicare}%`
                  : '—',
              },
              { label: 'IQR (Q3 − Q1)', val: formatCurrency(singleGroup.iqr, singleGroup.currency) },
              { label: 'Upper IQR Bound', val: formatCurrency(singleGroup.upper_bound, singleGroup.currency) },
            ].map((m) => (
              <div key={m.label} className="card p-3.5">
                <p className="text-[11px] uppercase tracking-wide font-semibold text-slate-500">
                  {m.label}
                </p>
                <p className="mt-1 text-base font-bold text-navy-900">{m.val}</p>
              </div>
            ))}
          </div>

          <div className="card p-5">
            <div className="mb-3">
              <h3 className="text-sm font-semibold text-navy-900">
                Benchmark vs Medicare: {singleGroup.procedure_code} — {singleGroup.procedure_name}
              </h3>
              <p className="text-xs text-slate-500">
                {singleGroup.payer_name} · {data.peer_mode} · {singleGroup.currency}
              </p>
            </div>
            <BenchmarkBoundsChart records={activeRecords} group={singleGroup} />
          </div>
        </>
      )}

      {/* DRG Severity Ladder & 2026 Paid-vs-Negotiated Gap Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="card p-5">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div>
              <h3 className="text-sm font-semibold text-navy-900">DRG Severity Ladder (MCC vs CC vs w/o)</h3>
              <p className="text-xs text-slate-500">Inverted hospitals appear first — higher severity should price higher</p>
            </div>
            {(ps2Charts?.available_families || []).length > 0 && (
              <select
                value={ladderFamily || ps2Charts?.selected_family || ''}
                onChange={(e) => setLadderFamily(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs"
              >
                {ps2Charts.available_families.map((fam) => (
                  <option key={fam} value={fam}>
                    Family {fam}
                  </option>
                ))}
              </select>
            )}
          </div>
          <SeverityLadderChart data={ps2Charts?.severity_ladder || []} currency="USD" />
        </div>

        <div className="card p-5">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div>
              <h3 className="text-sm font-semibold text-navy-900">Contracted vs Actual Paid Median</h3>
              <p className="text-xs text-slate-500">Largest absolute gaps between negotiated/total rate and actual paid median</p>
            </div>
            {(ps2Charts?.available_codes || []).length > 0 && (
              <select
                value={gapCode || ps2Charts?.selected_code || ''}
                onChange={(e) => setGapCode(e.target.value)}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs max-w-[200px]"
              >
                {ps2Charts.available_codes.map((c) => (
                  <option key={c.code} value={c.code}>
                    {c.code} — {c.name.slice(0, 24)}
                  </option>
                ))}
              </select>
            )}
          </div>
          <PaidVsNegotiatedChart data={ps2Charts?.paid_vs_negotiated || []} currency="USD" />
        </div>
      </div>

      <div className="card overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200">
          <h3 className="text-sm font-semibold text-navy-900">
            Normalized $/Case Benchmark Table ({activeRecords.length} records)
          </h3>
          <p className="text-xs text-slate-500">{data.notice}</p>
        </div>

        {activeRecords.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500">
            No records match the selected comparability filters.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full">
              <thead>
                <tr>
                  <th className="table-header-cell">Hospital</th>
                  <th className="table-header-cell">Code / Peer Context</th>
                  <th className="table-header-cell">Methodology</th>
                  <th className="table-header-cell text-right">Normalized $/Case</th>
                  <th className="table-header-cell text-right">Est. Medicare</th>
                  <th className="table-header-cell text-right">% Med.</th>
                  <th className="table-header-cell text-right">2026 Paid Med (P10–P90)</th>
                  <th className="table-header-cell text-right">Dev %</th>
                  <th className="table-header-cell">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {activeRecords.map((r) => (
                  <tr key={r.pricing_record_id} className="hover:bg-slate-50/70">
                    <td className="table-cell font-medium text-navy-900 whitespace-nowrap">
                      {r.hospital_name}
                      <div className="text-[10px] text-slate-500">
                        {r.hospital_region || '—'} · {r.teaching_status || '—'}
                      </div>
                    </td>
                    <td className="table-cell text-xs">
                      <span className="font-mono bg-slate-100 px-1.5 py-0.5 rounded mr-1">
                        {r.procedure_code}
                      </span>
                      <span className="text-slate-600">{r.payer_name}</span>
                    </td>
                    <td className="table-cell text-xs">
                      <span className="font-medium text-teal-700">{r.methodology}</span>
                      {r.normalization_formula && r.methodology !== 'case_rate' && (
                        <div className="text-[10px] text-slate-500 max-w-[190px] truncate" title={r.normalization_formula}>
                          {r.normalization_formula}
                        </div>
                      )}
                    </td>
                    <td className="table-cell text-right font-semibold text-navy-900 whitespace-nowrap">
                      {formatCurrency(r.negotiated_rate, r.currency)}
                    </td>
                    <td className="table-cell text-right whitespace-nowrap text-xs">
                      {r.medicare_expected_rate
                        ? formatCurrency(r.medicare_expected_rate, r.currency)
                        : '—'}
                    </td>
                    <td className="table-cell text-right whitespace-nowrap text-xs font-semibold">
                      {r.pct_of_medicare ? `${r.pct_of_medicare}%` : '—'}
                    </td>
                    <td className="table-cell text-right whitespace-nowrap text-[11px] text-slate-600">
                      {r.median_allowed_amount ? (
                        <div>
                          <div className="font-medium text-navy-900">
                            {formatCurrency(r.median_allowed_amount, r.currency)}
                          </div>
                          <div>
                            {r.allowed_p10 ? formatCurrency(r.allowed_p10, r.currency) : '—'}–
                            {r.allowed_p90 ? formatCurrency(r.allowed_p90, r.currency) : '—'}
                            {r.claim_count ? ` (n=${r.claim_count})` : ''}
                          </div>
                        </div>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td
                      className={`table-cell text-right font-semibold whitespace-nowrap ${
                        Math.abs(r.deviation_pct) > 25 ? 'text-rose-600' : 'text-slate-700'
                      }`}
                    >
                      {formatPercent(r.deviation_pct)}
                    </td>
                    <td className="table-cell whitespace-nowrap">
                      <StatusBadge status={r.combined_status} />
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

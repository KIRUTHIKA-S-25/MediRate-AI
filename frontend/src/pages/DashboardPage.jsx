import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Building2,
  FileSpreadsheet,
  Percent,
  Stethoscope,
} from 'lucide-react';
import { MediRateAPI, extractErrorMessage } from '../services/api';
import { StatCard } from '../components/StatCard';
import { DispositionBadge, PriorityBadge, StatusBadge } from '../components/StatusBadge';
import { EmptyState, ErrorState, LoadingState } from '../components/EmptyState';
import {
  AlgorithmComparisonChart,
  HospitalComparisonChart,
  MedicarePctChart,
  NormalVsFlaggedChart,
  PriceDistributionChart,
} from '../charts/DashboardCharts';
import { formatCurrency, formatNumber, formatPercent } from '../utils/format';

export function DashboardPage({ datasetId, anonymize, refreshKey, onNavigate, onDataChanged }) {
  const [data, setData] = useState(null);
  const [selectedProcedure, setSelectedProcedure] = useState('');
  const prevDatasetIdRef = useRef(datasetId);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [seeding, setSeeding] = useState(false);

  const loadDashboard = useCallback(
    async (procOverride) => {
      const datasetChanged = prevDatasetIdRef.current !== datasetId;
      if (datasetChanged) {
        prevDatasetIdRef.current = datasetId;
      }

      setLoading(true);
      setError('');
      try {
        const params = { anonymize };
        if (datasetId) params.dataset_id = datasetId;
        const proc = datasetChanged
          ? ''
          : procOverride !== undefined
          ? procOverride
          : selectedProcedure;
        if (proc) params.procedure_code = proc;
        const res = await MediRateAPI.getDashboard(params);
        setData(res);
        if (datasetChanged) {
          setSelectedProcedure(res?.selected_procedure?.code || '');
        } else if (!proc && res?.selected_procedure?.code) {
          setSelectedProcedure(res.selected_procedure.code);
        }
      } catch (err) {
        setError(extractErrorMessage(err));
      } finally {
        setLoading(false);
      }
    },
    [datasetId, anonymize, selectedProcedure]
  );

  useEffect(() => {
    loadDashboard();
  }, [datasetId, anonymize, refreshKey, selectedProcedure, loadDashboard]);

  const handleLoadPs2Sample = async () => {
    setSeeding(true);
    try {
      const res = await MediRateAPI.loadPs2Sample();
      onDataChanged(res.dataset_id);
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setSeeding(false);
    }
  };

  if (loading && !data) return <LoadingState message="Calculating dashboard statistics from backend..." />;
  if (error) return <ErrorState message={error} onRetry={() => loadDashboard()} />;
  if (!data?.has_data) {
    return (
      <EmptyState
        title="No hospital pricing dataset loaded"
        description="Upload a CSV or JSON Machine-Readable File (MRF), or load the PS2 Top-DRG synthetic demonstration dataset."
        actionLabel={seeding ? 'Loading PS2 dataset...' : 'Load PS2 Top-DRG Demo'}
        onAction={handleLoadPs2Sample}
      />
    );
  }

  const { kpis, selected_procedure: sp } = data;
  const currency = sp?.currency || 'USD';
  const peerMedian = data.hospital_price_comparison?.[0]?.peer_median || 0;

  return (
    <div className="space-y-6">
      {/* Primary KPI Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-5 gap-4">
        <StatCard
          title="Records Analysed"
          value={formatNumber(kpis.total_records_analysed)}
          subtitle={`${formatNumber(kpis.raw_records_uploaded)} raw · ${kpis.duplicate_count} dup · ${kpis.excluded_count} excl`}
          icon={FileSpreadsheet}
          accent="navy"
        />
        <StatCard
          title="Hospitals"
          value={formatNumber(kpis.hospital_count)}
          subtitle={`${formatNumber(kpis.payer_count)} payers · ${anonymize ? 'Anonymized' : 'Named'}`}
          icon={Building2}
          accent="teal"
        />
        <StatCard
          title="Unique Codes / DRGs"
          value={formatNumber(kpis.procedure_count)}
          subtitle={`${formatNumber(kpis.comparable_groups)} comparable groups`}
          icon={Stethoscope}
          accent="navy"
        />
        <StatCard
          title="Review Leads Flagged"
          value={formatNumber(kpis.potential_anomalies)}
          subtitle={`${kpis.flagged_percentage.toFixed(1)}% of valid records`}
          icon={AlertTriangle}
          accent="rose"
        />
        <StatCard
          title="Median % of Medicare"
          value={kpis.median_pct_of_medicare ? `${kpis.median_pct_of_medicare}%` : '—'}
          subtitle={
            kpis.total_exposure_vs_median > 0
              ? `$ at stake: ${formatCurrency(kpis.total_exposure_vs_median, 'USD')}`
              : 'Estimated IPPS baseline'
          }
          icon={Percent}
          accent="amber"
        />
      </div>

      {/* Exposure & Priority Strip */}
      <div className="grid grid-cols-2 sm:grid-cols-6 gap-3">
        {[
          {
            label: 'Est. $ at Stake (vs Med.)',
            val: formatCurrency(kpis.total_exposure_vs_median || 0, 'USD'),
            tone: 'text-rose-700',
          },
          { label: 'High Priority Leads', val: formatNumber(kpis.high_priority_count || 0), tone: 'text-rose-700' },
          { label: 'Confirmed Leads', val: formatNumber(kpis.confirmed_count || 0), tone: 'text-navy-900' },
          { label: 'Severity Inversions', val: formatNumber(kpis.severity_inversion_count || 0), tone: 'text-purple-700' },
          { label: 'Charge Inflation (≥6×)', val: formatNumber(kpis.charge_inflation_count || 0), tone: 'text-orange-700' },
          {
            label: 'Ghost / Mix-ups',
            val: formatNumber((kpis.ghost_rate_count || 0) + (kpis.code_mixup_count || 0)),
            tone: 'text-slate-900',
          },
        ].map((item) => (
          <div key={item.label} className="card px-3.5 py-2.5">
            <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500 truncate">
              {item.label}
            </p>
            <p className={`text-base font-bold mt-0.5 ${item.tone}`}>{item.val}</p>
          </div>
        ))}
      </div>

      {/* Main Charts Row */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="card p-5 lg:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
            <div>
              <h3 className="text-sm font-semibold text-navy-900">
                Hospital-wise Price Comparison ($/Case)
              </h3>
              <p className="text-xs text-slate-500 mt-0.5">
                {sp
                  ? `${sp.code} — ${sp.name} (${sp.billing_class || 'all'}, ${currency})`
                  : 'Select a procedure / MS-DRG'}
              </p>
            </div>
            <select
              value={selectedProcedure}
              onChange={(e) => setSelectedProcedure(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 focus:border-teal-600 focus:outline-none max-w-[260px]"
            >
              {data.available_procedures.map((p) => (
                <option key={p.code} value={p.code}>
                  {p.code} — {p.name} ({p.currency})
                </option>
              ))}
            </select>
          </div>
          <HospitalComparisonChart
            data={data.hospital_price_comparison}
            currency={currency}
            peerMedian={peerMedian}
          />
          <p className="mt-2 text-[11px] text-slate-500">
            Rose bars indicate a hospital has at least one flagged rate for the selected comparable DRG/procedure category.
          </p>
        </div>

        <div className="card p-5">
          <h3 className="text-sm font-semibold text-navy-900">Normal vs Flagged Records</h3>
          <p className="text-xs text-slate-500 mt-0.5 mb-2">
            Statistical, ML &amp; structural signals
          </p>
          <NormalVsFlaggedChart data={data.normal_vs_flagged} />
        </div>
      </div>

      {/* Medicare % & Algorithm Breakdown Row */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="card p-5">
          <h3 className="text-sm font-semibold text-navy-900">
            Median Commercial Rate as % of Estimated Medicare
          </h3>
          <p className="text-xs text-slate-500 mt-0.5 mb-3">
            CMS IPPS approximation: DRG weight × wage-adjusted base rate (100% dashed line)
          </p>
          <MedicarePctChart data={data.medicare_pct_by_drg} />
        </div>

        <div className="card p-5">
          <h3 className="text-sm font-semibold text-navy-900">Detection Signals Breakdown</h3>
          <p className="text-xs text-slate-500 mt-0.5 mb-3">
            IQR, Isolation Forest, Severity Inversions, Charge Inflation &amp; Data Quality Rules
          </p>
          <AlgorithmComparisonChart data={data.algorithm_breakdown} />
        </div>
      </div>

      {/* Price Distribution Row + Top DRG Table */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="card p-5">
          <h3 className="text-sm font-semibold text-navy-900">Price Distribution Histogram</h3>
          <p className="text-xs text-slate-500 mt-0.5 mb-3">
            Normalized $/case distribution for {sp ? `${sp.code} (${currency})` : 'selection'}
          </p>
          <PriceDistributionChart data={data.price_distribution} currency={currency} />
        </div>

        <div className="card overflow-hidden lg:col-span-2">
          <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold text-navy-900">Top MS-DRG / Procedure Summary</h3>
              <p className="text-xs text-slate-500">Click any row to inspect hospital comparison above</p>
            </div>
          </div>
          <div className="overflow-x-auto max-h-[300px]">
            <table className="min-w-full">
              <thead className="sticky top-0 z-10">
                <tr>
                  <th className="table-header-cell">Code</th>
                  <th className="table-header-cell text-right">Peer Median</th>
                  <th className="table-header-cell text-right">% Medicare</th>
                  <th className="table-header-cell text-right">Claims</th>
                  <th className="table-header-cell text-right">Anomalies</th>
                  <th className="table-header-cell text-right">Sev. Inv.</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(data.top_drgs || []).map((d) => (
                  <tr
                    key={d.procedure_code}
                    onClick={() => setSelectedProcedure(d.procedure_code)}
                    className="cursor-pointer hover:bg-teal-50/40"
                  >
                    <td className="table-cell text-xs">
                      <span className="font-mono font-semibold bg-slate-100 px-1.5 py-0.5 rounded mr-1.5">
                        {d.procedure_code}
                      </span>
                      <span className="text-slate-600">{d.procedure_name.slice(0, 40)}</span>
                    </td>
                    <td className="table-cell text-right font-semibold text-navy-900 whitespace-nowrap">
                      {formatCurrency(d.median_rate, 'USD')}
                    </td>
                    <td className="table-cell text-right whitespace-nowrap">
                      {d.median_pct_of_medicare ? `${d.median_pct_of_medicare}%` : '—'}
                    </td>
                    <td className="table-cell text-right whitespace-nowrap">
                      {d.total_claims ? formatNumber(d.total_claims) : '—'}
                    </td>
                    <td className="table-cell text-right font-semibold text-rose-600 whitespace-nowrap">
                      {d.anomaly_count}
                    </td>
                    <td className="table-cell text-right font-semibold text-purple-700 whitespace-nowrap">
                      {d.severity_inversion_count}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* Recent Anomaly Alerts Table */}
      <div className="card overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-rose-600" />
            <h3 className="text-sm font-semibold text-navy-900">Top Priority Anomaly Leads</h3>
          </div>
          <button
            onClick={() => onNavigate('anomalies')}
            className="inline-flex items-center gap-1 text-xs font-semibold text-teal-700 hover:text-teal-800"
          >
            <span>Inspect all leads &amp; hypotheses</span>
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>

        {data.recent_anomalies.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500">
            No potential anomalies detected in the active dataset.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full">
              <thead>
                <tr>
                  <th className="table-header-cell">Hospital</th>
                  <th className="table-header-cell">Code / DRG</th>
                  <th className="table-header-cell">Payer</th>
                  <th className="table-header-cell text-right">$/Case</th>
                  <th className="table-header-cell text-right">$ at Stake</th>
                  <th className="table-header-cell">Priority</th>
                  <th className="table-header-cell">Disposition</th>
                  <th className="table-header-cell">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.recent_anomalies.map((row) => (
                  <tr key={row.id} className="hover:bg-slate-50/70">
                    <td className="table-cell font-medium text-navy-900 whitespace-nowrap">
                      {row.hospital_name}
                    </td>
                    <td className="table-cell text-xs">
                      <span className="font-mono bg-slate-100 px-1.5 py-0.5 rounded mr-1.5">
                        {row.procedure_code}
                      </span>
                      <span className="text-slate-600">{row.procedure_name.slice(0, 32)}</span>
                    </td>
                    <td className="table-cell whitespace-nowrap">{row.payer_name}</td>
                    <td className="table-cell text-right font-semibold text-navy-900 whitespace-nowrap">
                      {formatCurrency(row.negotiated_rate, row.currency)}
                    </td>
                    <td className="table-cell text-right font-semibold text-rose-700 whitespace-nowrap">
                      {row.exposure_vs_median > 0
                        ? formatCurrency(row.exposure_vs_median, row.currency)
                        : '—'}
                    </td>
                    <td className="table-cell whitespace-nowrap">
                      <PriorityBadge tier={row.priority_tier} />
                    </td>
                    <td className="table-cell whitespace-nowrap">
                      <DispositionBadge status={row.disposition_status} />
                    </td>
                    <td className="table-cell whitespace-nowrap">
                      <StatusBadge status={row.combined_status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <p className="text-xs text-slate-500 text-center">{data.notice}</p>
    </div>
  );
}

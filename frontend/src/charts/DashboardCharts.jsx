import React from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { formatCurrency } from '../utils/format';

export function HospitalComparisonChart({ data, currency = 'USD', peerMedian }) {
  if (!data || data.length === 0) {
    return (
      <div className="h-72 flex items-center justify-center text-sm text-slate-400">
        No comparable hospital pricing data for this selection.
      </div>
    );
  }

  return (
    <div className="h-72 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 12, right: 20, left: 8, bottom: 26 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
          <XAxis
            dataKey="short_name"
            tick={{ fill: '#475569', fontSize: 10 }}
            interval={0}
            angle={-22}
            textAnchor="end"
            height={58}
          />
          <YAxis
            tick={{ fill: '#475569', fontSize: 11 }}
            tickFormatter={(v) => formatCurrency(v, currency)}
            width={78}
          />
          <Tooltip
            contentStyle={{
              backgroundColor: '#FFFFFF',
              border: '1px solid #E2E8F0',
              borderRadius: '8px',
              fontSize: '12px',
            }}
            formatter={(val, name) => [
              formatCurrency(val, currency),
              name === 'max_rate' ? 'Max Rate' : 'Hospital Median',
            ]}
            labelFormatter={(_, payload) => payload?.[0]?.payload?.hospital_name || ''}
          />
          <Legend wrapperStyle={{ fontSize: '12px', paddingTop: '4px' }} />
          {peerMedian > 0 && (
            <ReferenceLine
              y={peerMedian}
              stroke="#0F2942"
              strokeDasharray="5 4"
              strokeWidth={1.5}
              label={{
                value: `Median ${formatCurrency(peerMedian, currency)}`,
                position: 'insideTopRight',
                fill: '#0F2942',
                fontSize: 11,
              }}
            />
          )}
          <Bar dataKey="max_rate" name="Max Rate" radius={[4, 4, 0, 0]} maxBarSize={32}>
            {data.map((entry, idx) => (
              <Cell key={idx} fill={entry.has_anomaly ? '#E11D48' : '#0D9488'} />
            ))}
          </Bar>
          <Bar dataKey="median_rate" name="Hospital Median" fill="#0F2942" radius={[4, 4, 0, 0]} maxBarSize={32} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function MedicarePctChart({ data }) {
  if (!data || data.length === 0) {
    return (
      <div className="h-64 flex items-center justify-center text-sm text-slate-400">
        Medicare % benchmark is available for MS-DRG inpatient datasets.
      </div>
    );
  }

  return (
    <div className="h-64 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 12, right: 20, left: 4, bottom: 20 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
          <XAxis dataKey="code" tick={{ fill: '#475569', fontSize: 11 }} />
          <YAxis
            tick={{ fill: '#475569', fontSize: 11 }}
            tickFormatter={(v) => `${v}%`}
            width={52}
          />
          <Tooltip
            contentStyle={{
              backgroundColor: '#FFFFFF',
              border: '1px solid #E2E8F0',
              borderRadius: '8px',
              fontSize: '12px',
            }}
            formatter={(val) => [`${val}% of Medicare`, 'Median Negotiated']}
            labelFormatter={(_, payload) => payload?.[0]?.payload?.procedure_name || ''}
          />
          <ReferenceLine
            y={100}
            stroke="#0F2942"
            strokeDasharray="4 4"
            strokeWidth={1.5}
            label={{ value: '100% Medicare', position: 'insideTopRight', fill: '#0F2942', fontSize: 10 }}
          />
          <Bar dataKey="median_pct_of_medicare" name="% of Medicare" radius={[4, 4, 0, 0]} maxBarSize={42}>
            {data.map((entry, idx) => (
              <Cell
                key={idx}
                fill={entry.median_pct_of_medicare >= 180 ? '#E11D48' : '#0D9488'}
              />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function NormalVsFlaggedChart({ data }) {
  const nonZero = (data || []).filter((d) => d.value > 0);
  if (nonZero.length === 0) {
    return (
      <div className="h-64 flex items-center justify-center text-sm text-slate-400">
        Run anomaly detection to populate breakdown.
      </div>
    );
  }

  return (
    <div className="h-64 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie
            data={nonZero}
            dataKey="value"
            nameKey="name"
            cx="50%"
            cy="50%"
            innerRadius={56}
            outerRadius={86}
            paddingAngle={3}
          >
            {nonZero.map((entry, index) => (
              <Cell key={`cell-${index}`} fill={entry.color} />
            ))}
          </Pie>
          <Tooltip
            contentStyle={{
              backgroundColor: '#FFFFFF',
              border: '1px solid #E2E8F0',
              borderRadius: '8px',
              fontSize: '12px',
            }}
            formatter={(val, name) => [`${val} records`, name]}
          />
          <Legend wrapperStyle={{ fontSize: '12px' }} />
        </PieChart>
      </ResponsiveContainer>
    </div>
  );
}

export function PriceDistributionChart({ data, currency = 'USD' }) {
  if (!data || data.length === 0) {
    return (
      <div className="h-64 flex items-center justify-center text-sm text-slate-400">
        No pricing distribution available.
      </div>
    );
  }

  return (
    <div className="h-64 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 12, right: 16, left: 4, bottom: 20 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
          <XAxis
            dataKey="range_label"
            tick={{ fill: '#475569', fontSize: 10 }}
            angle={-18}
            textAnchor="end"
            height={50}
          />
          <YAxis allowDecimals={false} tick={{ fill: '#475569', fontSize: 11 }} width={36} />
          <Tooltip
            contentStyle={{
              backgroundColor: '#FFFFFF',
              border: '1px solid #E2E8F0',
              borderRadius: '8px',
              fontSize: '12px',
            }}
            formatter={(val) => [`${val} records`, 'Frequency']}
            labelFormatter={(lbl) => `Range (${currency}): ${lbl}`}
          />
          <Bar dataKey="count" name="Records" fill="#163A5C" radius={[4, 4, 0, 0]} maxBarSize={44} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function AlgorithmComparisonChart({ data }) {
  if (!data || data.length === 0) {
    return (
      <div className="h-64 flex items-center justify-center text-sm text-slate-400">
        No algorithm comparison data.
      </div>
    );
  }

  return (
    <div className="h-64 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} layout="vertical" margin={{ top: 8, right: 20, left: 20, bottom: 8 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" horizontal={false} />
          <XAxis type="number" allowDecimals={false} tick={{ fill: '#475569', fontSize: 11 }} />
          <YAxis
            dataKey="algorithm"
            type="category"
            width={145}
            tick={{ fill: '#334155', fontSize: 11 }}
          />
          <Tooltip
            contentStyle={{
              backgroundColor: '#FFFFFF',
              border: '1px solid #E2E8F0',
              borderRadius: '8px',
              fontSize: '12px',
            }}
            formatter={(val) => [`${val} records`, 'Flagged']}
          />
          <Bar dataKey="count" fill="#0D9488" radius={[0, 4, 4, 0]} barSize={20} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function BenchmarkBoundsChart({ records, group }) {
  if (!records || records.length === 0 || !group) {
    return (
      <div className="h-80 flex items-center justify-center text-sm text-slate-400">
        Select a single comparable group to inspect statistical bounds and Medicare baseline.
      </div>
    );
  }

  const chartData = records.map((r) => ({
    hospital: r.hospital_name.replace(' [DEMO]', '').replace(' Medical Center', '').replace(' Hospital', ''),
    fullName: r.hospital_name,
    rate: Number(r.negotiated_rate),
    isAnomaly: Boolean(r.is_anomaly),
    deviation: r.deviation_pct,
    pctMedicare: r.pct_of_medicare,
  }));

  const currency = group.currency || 'USD';

  return (
    <div className="h-80 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={chartData} margin={{ top: 18, right: 24, left: 12, bottom: 28 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
          <XAxis
            dataKey="hospital"
            tick={{ fill: '#475569', fontSize: 10 }}
            interval={0}
            angle={-20}
            textAnchor="end"
            height={58}
          />
          <YAxis
            tick={{ fill: '#475569', fontSize: 11 }}
            tickFormatter={(v) => formatCurrency(v, currency)}
            width={82}
          />
          <Tooltip
            contentStyle={{
              backgroundColor: '#FFFFFF',
              border: '1px solid #E2E8F0',
              borderRadius: '8px',
              fontSize: '12px',
            }}
            formatter={(val) => [formatCurrency(val, currency), 'Normalized $/Case']}
            labelFormatter={(_, payload) => {
              const p = payload?.[0]?.payload;
              if (!p) return '';
              const medTxt = p.pctMedicare ? ` · ${p.pctMedicare}% of Medicare` : '';
              return `${p.fullName} (${p.deviation > 0 ? '+' : ''}${p.deviation}% vs median${medTxt})`;
            }}
          />
          <ReferenceLine
            y={group.median_rate}
            stroke="#0F2942"
            strokeWidth={2}
            strokeDasharray="4 4"
            label={{
              value: `Peer Median ${formatCurrency(group.median_rate, currency)}`,
              position: 'insideTopRight',
              fill: '#0F2942',
              fontSize: 11,
            }}
          />
          {group.medicare_expected_median > 0 && (
            <ReferenceLine
              y={group.medicare_expected_median}
              stroke="#0284C7"
              strokeWidth={1.5}
              strokeDasharray="3 3"
              label={{
                value: `Est. Medicare ${formatCurrency(group.medicare_expected_median, currency)}`,
                position: 'insideBottomLeft',
                fill: '#0369A1',
                fontSize: 10,
              }}
            />
          )}
          {group.is_comparable && (
            <>
              <ReferenceLine
                y={group.upper_bound}
                stroke="#E11D48"
                strokeWidth={1.5}
                strokeDasharray="6 3"
                label={{
                  value: `Upper IQR ${formatCurrency(group.upper_bound, currency)}`,
                  position: 'insideBottomRight',
                  fill: '#BE123C',
                  fontSize: 10,
                }}
              />
              {group.lower_bound > 0 && (
                <ReferenceLine
                  y={group.lower_bound}
                  stroke="#D97706"
                  strokeWidth={1.5}
                  strokeDasharray="6 3"
                />
              )}
            </>
          )}
          <Bar dataKey="rate" radius={[4, 4, 0, 0]} maxBarSize={44}>
            {chartData.map((entry, idx) => (
              <Cell key={idx} fill={entry.isAnomaly ? '#E11D48' : '#0D9488'} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function SeverityLadderChart({ data, currency = 'USD' }) {
  if (!data || data.length === 0) {
    return (
      <div className="h-72 flex items-center justify-center text-sm text-slate-400">
        No multi-tier MS-DRG family records available for severity ladder comparison.
      </div>
    );
  }

  return (
    <div className="h-72 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 14, right: 20, left: 8, bottom: 30 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
          <XAxis
            dataKey="short_name"
            tick={{ fill: '#475569', fontSize: 10 }}
            interval={0}
            angle={-22}
            textAnchor="end"
            height={58}
          />
          <YAxis
            tick={{ fill: '#475569', fontSize: 11 }}
            tickFormatter={(v) => formatCurrency(v, currency)}
            width={78}
          />
          <Tooltip
            contentStyle={{
              backgroundColor: '#FFFFFF',
              border: '1px solid #E2E8F0',
              borderRadius: '8px',
              fontSize: '12px',
            }}
            formatter={(val, name) => [formatCurrency(val, currency), name]}
            labelFormatter={(_, payload) => {
              const p = payload?.[0]?.payload;
              return p ? `${p.hospital_name}${p.has_inversion ? ' ⚠ SEVERITY INVERSION' : ''}` : '';
            }}
          />
          <Legend wrapperStyle={{ fontSize: '12px' }} />
          <Bar dataKey="no_CC_MCC" name="w/o CC/MCC" fill="#94A3B8" radius={[3, 3, 0, 0]} maxBarSize={24} />
          <Bar dataKey="CC" name="w/ CC" fill="#0D9488" radius={[3, 3, 0, 0]} maxBarSize={24} />
          <Bar dataKey="MCC" name="w/ MCC (Highest Severity)" fill="#7C3AED" radius={[3, 3, 0, 0]} maxBarSize={24} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function PaidVsNegotiatedChart({ data, currency = 'USD' }) {
  if (!data || data.length === 0) {
    return (
      <div className="h-72 flex items-center justify-center text-sm text-slate-400">
        No records with 2026 actual allowed / median payment amounts available for this code.
      </div>
    );
  }

  return (
    <div className="h-72 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 14, right: 20, left: 8, bottom: 30 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
          <XAxis
            dataKey="short_name"
            tick={{ fill: '#475569', fontSize: 10 }}
            interval={0}
            angle={-22}
            textAnchor="end"
            height={58}
          />
          <YAxis
            tick={{ fill: '#475569', fontSize: 11 }}
            tickFormatter={(v) => formatCurrency(v, currency)}
            width={78}
          />
          <Tooltip
            contentStyle={{
              backgroundColor: '#FFFFFF',
              border: '1px solid #E2E8F0',
              borderRadius: '8px',
              fontSize: '12px',
            }}
            formatter={(val, name) => [formatCurrency(val, currency), name]}
            labelFormatter={(_, payload) => {
              const p = payload?.[0]?.payload;
              if (!p) return '';
              const pRange =
                p.allowed_p10 && p.allowed_p90
                  ? ` · P10–P90: ${formatCurrency(p.allowed_p10, currency)}–${formatCurrency(p.allowed_p90, currency)}`
                  : '';
              return `${p.hospital_name} (Gap: ${p.gap_pct > 0 ? '+' : ''}${p.gap_pct}%${pRange})`;
            }}
          />
          <Legend wrapperStyle={{ fontSize: '12px' }} />
          <Bar dataKey="negotiated_rate" name="Contracted / Total Payment" fill="#0F2942" radius={[3, 3, 0, 0]} maxBarSize={26} />
          <Bar dataKey="median_allowed" name="Actual Paid Median (2026 / Medicare)" fill="#0D9488" radius={[3, 3, 0, 0]} maxBarSize={26} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

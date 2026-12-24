import snapshotRaw from "@/data/public_snapshot.json";
import { parseJsonRecord, parseMathTrace, type ReviewStatus } from "@/lib/schemas";

interface SnapshotHospital {
  hospital_anon_id: string;
  state: string | null;
  hospital_type: string | null;
  ownership: string | null;
  teaching_status: string | null;
  bed_tier: string | null;
  wage_index: number | null;
  ccr: number | null;
  peer_group: string | null;
}

interface SnapshotCatalogItem {
  ms_drg: string;
  description: string;
  mdc: string | null;
  relative_weight: number | null;
  gmlos: number | null;
  amlos: number | null;
  severity_family: string | null;
  severity_tier: string | null;
  is_top_drg: boolean;
}

interface SnapshotBenchmark {
  benchmark_id: string;
  hospital_anon_id: string;
  ms_drg: string;
  payer_name: string;
  plan_name: string | null;
  rate_category: string;
  peer_group: string;
  normalized_dollars_per_case: number;
  conversion_method: string | null;
  raw_rate: number | null;
  conversion_multiplier: number | null;
  gross_charge: number | null;
  cash_price: number | null;
  estimated_cost: number | null;
  medicare_benchmark: number | null;
  pct_of_medicare: number | null;
  wage_adj_dollars: number | null;
  peer_median: number | null;
  peer_mad: number | null;
  peer_robust_z: number | null;
  median_allowed_2026: number | null;
  p10_allowed_2026: number | null;
  p90_allowed_2026: number | null;
  claim_count_2026: number | null;
}

interface SnapshotAnomaly {
  id: string;
  hospital_anon_id: string;
  ms_drg: string;
  peer_group: string | null;
  payer_name: string | null;
  plan_name: string | null;
  anomaly_type: string;
  severity_score: number;
  ml_anomaly_score: number | null;
  sensitivity_stability_score: number | null;
  explanation_text: string;
  root_cause_hypothesis: string;
  math_trace_json: string;
}

interface SnapshotQualityItem {
  hospital_anon_id: string;
  state: string | null;
  hospital_type: string | null;
  schema_formats: string | null;
  total_drg_rows: number;
  valid_rows: number;
  quarantined_rows: number;
  pct_valid: number | null;
  ghost_rate_pct: number | null;
  apr_drg_mixup_pct: number | null;
  missing_field_pct: number | null;
  paid_integrity_error_pct: number | null;
  pct_with_2026_allowed: number | null;
  conversion_method_mix_json: string;
}

interface SnapshotPayload {
  generated_at: string;
  data_provenance: string;
  total_benchmarks_in_db: number;
  hospitals_anon: SnapshotHospital[];
  drg_catalog: SnapshotCatalogItem[];
  drg_benchmarks: SnapshotBenchmark[];
  anomalies: SnapshotAnomaly[];
  quality_scorecard: SnapshotQualityItem[];
}

const snapshot = snapshotRaw as unknown as SnapshotPayload;

declare global {
  // eslint-disable-next-line no-var
  var __medirateSnapshotReviews:
    | Map<string, { review_status: ReviewStatus; auditor_note: string; updated_at: string }>
    | undefined;
}

function getSessionReviews() {
  if (!globalThis.__medirateSnapshotReviews) {
    globalThis.__medirateSnapshotReviews = new Map();
  }
  return globalThis.__medirateSnapshotReviews;
}

const hospById = new Map(snapshot.hospitals_anon.map((h) => [h.hospital_anon_id, h]));
const catByDrg = new Map(snapshot.drg_catalog.map((c) => [c.ms_drg, c]));

function median(values: number[]): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 !== 0 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

function round(val: number | null, digits = 1): number | null {
  if (val === null || !Number.isFinite(val)) return null;
  const factor = 10 ** digits;
  return Math.round(val * factor) / factor;
}

export function getSnapshotHealth() {
  const reviews = getSessionReviews();
  return {
    status: "ok",
    database: "snapshot_fallback",
    data_provenance: snapshot.data_provenance,
    generated_at: snapshot.generated_at,
    counts: {
      hospitals_anon: snapshot.hospitals_anon.length,
      drg_catalog: snapshot.drg_catalog.length,
      drg_benchmarks: snapshot.total_benchmarks_in_db || snapshot.drg_benchmarks.length,
      anomalies: snapshot.anomalies.length,
      quality_scorecard: snapshot.quality_scorecard.length,
      auditor_reviews: reviews.size,
    },
    timestamp: new Date().toISOString(),
  };
}

export function getSnapshotOverview() {
  const reviews = getSessionReviews();
  const totalDrgRows = snapshot.quality_scorecard.reduce((s, r) => s + r.total_drg_rows, 0);
  const validRows = snapshot.quality_scorecard.reduce((s, r) => s + r.valid_rows, 0);
  const quarantinedRows = snapshot.quality_scorecard.reduce((s, r) => s + r.quarantined_rows, 0);
  const commPct = snapshot.drg_benchmarks
    .filter((b) => b.rate_category === "commercial" && b.pct_of_medicare !== null)
    .map((b) => b.pct_of_medicare as number);

  const confirmedLeads = Array.from(reviews.values()).filter(
    (r) => r.review_status === "confirmed_lead"
  ).length;

  const bmByDrg = new Map<string, SnapshotBenchmark[]>();
  for (const b of snapshot.drg_benchmarks) {
    if (b.rate_category !== "commercial") continue;
    const arr = bmByDrg.get(b.ms_drg) ?? [];
    arr.push(b);
    bmByDrg.set(b.ms_drg, arr);
  }

  const anByDrg = new Map<string, number>();
  const anByType = new Map<string, number>();
  for (const a of snapshot.anomalies) {
    anByDrg.set(a.ms_drg, (anByDrg.get(a.ms_drg) ?? 0) + 1);
    anByType.set(a.anomaly_type, (anByType.get(a.anomaly_type) ?? 0) + 1);
  }

  const allDrgCodes = new Set<string>([...bmByDrg.keys(), ...anByDrg.keys()]);
  const top_drgs = Array.from(allDrgCodes)
    .map((ms_drg) => {
      const cat = catByDrg.get(ms_drg);
      const list = bmByDrg.get(ms_drg) ?? [];
      const anomaly_count = anByDrg.get(ms_drg) ?? 0;
      const benchmark_count = list.length;
      const medRate = median(list.map((b) => b.normalized_dollars_per_case));
      const medPct = median(
        list.filter((b) => b.pct_of_medicare !== null).map((b) => b.pct_of_medicare as number)
      );
      const spend_proxy = list.reduce(
        (s, b) => s + b.normalized_dollars_per_case * Math.max(1, b.claim_count_2026 || 1),
        0
      );
      return {
        ms_drg,
        description: cat?.description ?? `MS-DRG ${ms_drg}`,
        severity_family: cat?.severity_family ?? null,
        severity_tier: cat?.severity_tier ?? null,
        relative_weight: cat?.relative_weight ?? null,
        benchmark_count,
        anomaly_count,
        anomaly_density_pct:
          benchmark_count > 0 ? Math.round(((anomaly_count * 100) / benchmark_count) * 10) / 10 : 0,
        median_commercial_rate: round(medRate, 2),
        median_pct_of_medicare: round(medPct, 1),
        spend_proxy: Math.round(spend_proxy * 100) / 100,
      };
    })
    .sort((a, b) => b.anomaly_count - a.anomaly_count || b.spend_proxy - a.spend_proxy)
    .slice(0, 20);

  const top10Drgs = new Set(top_drgs.slice(0, 10).map((d) => d.ms_drg));
  const heatGroups = new Map<string, SnapshotBenchmark[]>();
  for (const b of snapshot.drg_benchmarks) {
    if (b.rate_category !== "commercial" || !top10Drgs.has(b.ms_drg)) continue;
    const key = `${b.hospital_anon_id}|${b.ms_drg}`;
    const arr = heatGroups.get(key) ?? [];
    arr.push(b);
    heatGroups.set(key, arr);
  }
  const heatmap = Array.from(heatGroups.entries())
    .map(([key, rows]) => {
      const [hospital_anon_id, ms_drg] = key.split("|");
      const hosp = hospById.get(hospital_anon_id);
      return {
        hospital_anon_id,
        state: hosp?.state ?? null,
        ms_drg,
        median_pct_of_medicare: round(
          median(rows.filter((r) => r.pct_of_medicare !== null).map((r) => r.pct_of_medicare as number)),
          1
        ),
        median_wage_adj_dollars: round(
          median(rows.filter((r) => r.wage_adj_dollars !== null).map((r) => r.wage_adj_dollars as number)),
          2
        ),
      };
    })
    .sort((a, b) => a.hospital_anon_id.localeCompare(b.hospital_anon_id) || a.ms_drg.localeCompare(b.ms_drg));

  const anomaly_breakdown = Array.from(anByType.entries())
    .map(([anomaly_type, count]) => ({ anomaly_type, count }))
    .sort((a, b) => b.count - a.count);

  const top_leads = [...snapshot.anomalies]
    .sort((a, b) => b.severity_score - a.severity_score)
    .slice(0, 4)
    .map((a) => {
      const mt = parseMathTrace(a.math_trace_json);
      return {
        id: a.id,
        hospital_anon_id: a.hospital_anon_id,
        state: hospById.get(a.hospital_anon_id)?.state ?? null,
        ms_drg: a.ms_drg,
        drg_description: catByDrg.get(a.ms_drg)?.description ?? `MS-DRG ${a.ms_drg}`,
        payer_name: a.payer_name,
        anomaly_type: a.anomaly_type,
        severity_score: a.severity_score,
        ml_anomaly_score: a.ml_anomaly_score,
        conversion_method: mt.conversion_method ?? null,
        pct_of_medicare: mt.pct_of_medicare ?? null,
        normalized_dollars_per_case: mt.normalized_dollars_per_case ?? null,
        explanation_text: a.explanation_text,
      };
    });

  return {
    data_source: "anonymized-snapshot" as const,
    data_provenance: snapshot.data_provenance,
    kpis: {
      hospitals_analyzed: snapshot.quality_scorecard.length || snapshot.hospitals_anon.length,
      total_drg_rows: totalDrgRows,
      valid_rows: validRows,
      quarantined_rows: quarantinedRows,
      anomalies_flagged: snapshot.anomalies.length,
      high_severity_anomalies: snapshot.anomalies.filter((a) => a.severity_score >= 75).length,
      confirmed_leads: confirmedLeads,
      median_pct_of_medicare: round(median(commPct), 1),
    },
    top_drgs,
    heatmap,
    anomaly_breakdown,
    top_leads,
  };
}

export function getSnapshotAnomalies(filters: {
  drg?: string;
  hospital?: string;
  peer_group?: string;
  anomaly_type?: string;
  conversion_method?: string;
  review_status?: ReviewStatus;
  min_severity: number;
  min_stability?: number;
  page: number;
  page_size: number;
}) {
  const reviews = getSessionReviews();
  const drgSet = filters.drg
    ? new Set(
        filters.drg
          .split(",")
          .map((d) => d.trim().padStart(3, "0"))
          .filter(Boolean)
      )
    : null;
  const typeSet = filters.anomaly_type
    ? new Set(
        filters.anomaly_type
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean)
      )
    : null;

  const filtered = snapshot.anomalies
    .map((a) => {
      const hosp = hospById.get(a.hospital_anon_id);
      const cat = catByDrg.get(a.ms_drg);
      const mt = parseMathTrace(a.math_trace_json);
      const rev = reviews.get(a.id);
      return {
        ...a,
        state: hosp?.state ?? null,
        teaching_status: hosp?.teaching_status ?? null,
        drg_description: cat?.description ?? null,
        math_trace: mt,
        review_status: rev?.review_status ?? ("unreviewed" as ReviewStatus),
        auditor_note: rev?.auditor_note ?? null,
        updated_at: rev?.updated_at ?? null,
      };
    })
    .filter((item) => {
      if (item.severity_score < filters.min_severity) return false;
      if (drgSet && drgSet.size > 0 && !drgSet.has(item.ms_drg)) return false;
      if (filters.hospital && item.hospital_anon_id !== filters.hospital) return false;
      if (filters.peer_group && item.peer_group !== filters.peer_group) return false;
      if (typeSet && typeSet.size > 0 && !typeSet.has(item.anomaly_type)) return false;
      if (filters.conversion_method && (item.math_trace.conversion_method ?? "") !== filters.conversion_method) {
        return false;
      }
      if (filters.review_status && item.review_status !== filters.review_status) return false;
      if (
        filters.min_stability !== undefined &&
        (item.sensitivity_stability_score ?? 1.0) < filters.min_stability
      ) {
        return false;
      }
      return true;
    })
    .sort((a, b) => b.severity_score - a.severity_score || a.id.localeCompare(b.id));

  const total = filtered.length;
  const offset = (filters.page - 1) * filters.page_size;
  const items = filtered.slice(offset, offset + filters.page_size);

  const drgs = Array.from(new Set(snapshot.anomalies.map((a) => a.ms_drg))).sort();
  const hospitals = Array.from(new Set(snapshot.anomalies.map((a) => a.hospital_anon_id))).sort();
  const peer_groups = Array.from(
    new Set(snapshot.anomalies.map((a) => a.peer_group).filter((v): v is string => Boolean(v)))
  ).sort();
  const anomaly_types = Array.from(new Set(snapshot.anomalies.map((a) => a.anomaly_type))).sort();
  const conversion_methods = Array.from(
    new Set(
      snapshot.anomalies
        .map((a) => parseMathTrace(a.math_trace_json).conversion_method)
        .filter((v): v is string => Boolean(v))
    )
  ).sort();

  return {
    items,
    pagination: {
      total,
      page: filters.page,
      page_size: filters.page_size,
      total_pages: Math.max(1, Math.ceil(total / filters.page_size)),
    },
    facets: {
      drgs,
      hospitals,
      peer_groups,
      anomaly_types,
      conversion_methods,
    },
  };
}

export function getSnapshotDrgExplorer(drg: string) {
  const catalog = catByDrg.get(drg) ?? null;
  const peer_distribution = snapshot.drg_benchmarks
    .filter((b) => b.ms_drg === drg)
    .map((b) => {
      const h = hospById.get(b.hospital_anon_id);
      return {
        benchmark_id: b.benchmark_id,
        hospital_anon_id: b.hospital_anon_id,
        state: h?.state ?? null,
        teaching_status: h?.teaching_status ?? null,
        payer_name: b.payer_name,
        plan_name: b.plan_name,
        rate_category: b.rate_category,
        peer_group: b.peer_group,
        normalized_dollars_per_case: b.normalized_dollars_per_case,
        conversion_method: b.conversion_method,
        raw_rate: b.raw_rate,
        conversion_multiplier: b.conversion_multiplier,
        wage_adj_dollars: b.wage_adj_dollars,
        medicare_benchmark: b.medicare_benchmark,
        pct_of_medicare: b.pct_of_medicare,
        peer_median: b.peer_median,
        peer_mad: b.peer_mad,
        peer_robust_z: b.peer_robust_z,
        gross_charge: b.gross_charge,
        cash_price: b.cash_price,
        estimated_cost: b.estimated_cost,
      };
    })
    .sort((a, b) => (a.wage_adj_dollars ?? 0) - (b.wage_adj_dollars ?? 0));

  const fam = catalog?.severity_family ?? null;
  const famCodes = new Map<string, string | null>();
  if (fam) {
    for (const c of snapshot.drg_catalog) {
      if (c.severity_family === fam) famCodes.set(c.ms_drg, c.severity_tier);
    }
  }
  const invKeys = new Set(
    snapshot.anomalies
      .filter((a) => a.anomaly_type === "DRG_SEVERITY_INVERSION")
      .map((a) => `${a.hospital_anon_id}|${a.ms_drg}|${a.payer_name}`)
  );

  const severity_chain = fam
    ? snapshot.drg_benchmarks
        .filter((b) => b.rate_category === "commercial" && famCodes.has(b.ms_drg))
        .map((b) => ({
          hospital_anon_id: b.hospital_anon_id,
          payer_name: b.payer_name,
          plan_name: b.plan_name,
          ms_drg: b.ms_drg,
          severity_tier: famCodes.get(b.ms_drg) ?? null,
          normalized_dollars_per_case: b.normalized_dollars_per_case,
          conversion_method: b.conversion_method,
          is_inverted: invKeys.has(`${b.hospital_anon_id}|${b.ms_drg}|${b.payer_name}`),
        }))
        .sort(
          (a, b) =>
            a.hospital_anon_id.localeCompare(b.hospital_anon_id) ||
            a.payer_name.localeCompare(b.payer_name) ||
            a.ms_drg.localeCompare(b.ms_drg)
        )
    : [];

  const paid_vs_contracted = snapshot.drg_benchmarks
    .filter((b) => b.ms_drg === drg && b.rate_category === "commercial" && b.median_allowed_2026 !== null)
    .map((b) => ({
      hospital_anon_id: b.hospital_anon_id,
      payer_name: b.payer_name,
      conversion_method: b.conversion_method,
      normalized_dollars_per_case: b.normalized_dollars_per_case,
      median_allowed_2026: b.median_allowed_2026 as number,
      p10_allowed_2026: b.p10_allowed_2026,
      p90_allowed_2026: b.p90_allowed_2026,
      claim_count_2026: b.claim_count_2026,
    }));

  const available_drgs = Array.from(new Set(snapshot.drg_benchmarks.map((b) => b.ms_drg)))
    .sort()
    .map((code) => ({
      ms_drg: code,
      description: catByDrg.get(code)?.description ?? `MS-DRG ${code}`,
    }));

  return {
    drg,
    catalog,
    available_drgs,
    peer_distribution,
    severity_chain,
    paid_vs_contracted,
  };
}

export function getSnapshotQuality() {
  const items = [...snapshot.quality_scorecard]
    .sort((a, b) => a.hospital_anon_id.localeCompare(b.hospital_anon_id))
    .map((r) => ({
      ...r,
      conversion_method_mix: parseJsonRecord(r.conversion_method_mix_json),
    }));

  const totals = items.reduce(
    (acc, r) => {
      acc.total_drg_rows += r.total_drg_rows;
      acc.valid_rows += r.valid_rows;
      acc.quarantined_rows += r.quarantined_rows;
      return acc;
    },
    { hospitals: items.length, total_drg_rows: 0, valid_rows: 0, quarantined_rows: 0 }
  );

  return { totals, items };
}

export function getSnapshotSandbox() {
  const topAnom = new Map<string, SnapshotAnomaly>();
  for (const a of snapshot.anomalies) {
    const key = `${a.hospital_anon_id}|${a.ms_drg}|${a.payer_name ?? ""}`;
    const prev = topAnom.get(key);
    if (!prev || a.severity_score > prev.severity_score) {
      topAnom.set(key, a);
    }
  }
  const invKeys = new Set(
    snapshot.anomalies
      .filter((a) => a.anomaly_type === "DRG_SEVERITY_INVERSION")
      .map((a) => `${a.hospital_anon_id}|${a.ms_drg}|${a.payer_name ?? ""}`)
  );

  const targetFams = new Set(["190-192", "871-872", "291-293", "064-066", "469-470"]);
  const rows = snapshot.drg_benchmarks
    .filter((b) => {
      if (b.rate_category !== "commercial") return false;
      const c = catByDrg.get(b.ms_drg);
      const hasAnom = topAnom.has(`${b.hospital_anon_id}|${b.ms_drg}|${b.payer_name}`);
      return hasAnom || Boolean(c && (c.is_top_drg || (c.severity_family && targetFams.has(c.severity_family))));
    })
    .map((b) => {
      const h = hospById.get(b.hospital_anon_id);
      const c = catByDrg.get(b.ms_drg);
      const a = topAnom.get(`${b.hospital_anon_id}|${b.ms_drg}|${b.payer_name}`);
      return {
        benchmark_id: b.benchmark_id,
        hospital_anon_id: b.hospital_anon_id,
        state: h?.state ?? null,
        wage_index: h?.wage_index ?? null,
        ccr: h?.ccr ?? null,
        ms_drg: b.ms_drg,
        description: c?.description ?? null,
        severity_family: c?.severity_family ?? null,
        severity_tier: c?.severity_tier ?? null,
        gmlos: c?.gmlos ?? null,
        amlos: c?.amlos ?? null,
        payer_name: b.payer_name,
        plan_name: b.plan_name,
        peer_group: b.peer_group,
        conversion_method: b.conversion_method,
        raw_rate: b.raw_rate,
        conversion_multiplier: b.conversion_multiplier,
        normalized_dollars_per_case: b.normalized_dollars_per_case,
        gross_charge: b.gross_charge,
        estimated_cost: b.estimated_cost,
        medicare_benchmark: b.medicare_benchmark,
        pct_of_medicare: b.pct_of_medicare,
        wage_adj_dollars: b.wage_adj_dollars,
        peer_median: b.peer_median,
        peer_robust_z: b.peer_robust_z,
        median_allowed_2026: b.median_allowed_2026,
        p10_allowed_2026: b.p10_allowed_2026,
        p90_allowed_2026: b.p90_allowed_2026,
        claim_count_2026: b.claim_count_2026,
        anomaly_id: a?.id ?? null,
        anomaly_type: a?.anomaly_type ?? null,
        severity_score: a?.severity_score ?? null,
        is_inverted: invKeys.has(`${b.hospital_anon_id}|${b.ms_drg}|${b.payer_name}`),
      };
    });

  return { rows };
}

export function patchSnapshotReview(
  anomalyId: string,
  review_status: ReviewStatus,
  auditor_note: string
) {
  const exists = snapshot.anomalies.some((a) => a.id === anomalyId);
  if (!exists) return null;
  const saved = {
    review_status,
    auditor_note,
    updated_at: new Date().toISOString(),
  };
  getSessionReviews().set(anomalyId, saved);
  return {
    anomaly_id: anomalyId,
    ...saved,
  };
}

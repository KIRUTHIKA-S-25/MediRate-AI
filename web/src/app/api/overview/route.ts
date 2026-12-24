import { unstable_cache } from "next/cache";
import { NextResponse } from "next/server";
import { handleApiError } from "@/lib/api-response";
import { hasDatabaseUrl, queryRows } from "@/lib/db";
import { getSnapshotOverview } from "@/lib/snapshot";

export const dynamic = "force-dynamic";

const getCachedOverview = unstable_cache(
  async () => {
    const [kpiRow] = await queryRows<{
      hospitals_analyzed: string;
      total_drg_rows: string;
      valid_rows: string;
      quarantined_rows: string;
      anomalies_flagged: string;
      high_severity_anomalies: string;
      confirmed_leads: string;
      median_pct_of_medicare: string | null;
    }>(`
      SELECT
        (SELECT COUNT(*) FROM hospitals_anon)::text AS hospitals_analyzed,
        (SELECT COALESCE(SUM(total_drg_rows), 0) FROM quality_scorecard)::text AS total_drg_rows,
        (SELECT COALESCE(SUM(valid_rows), 0) FROM quality_scorecard)::text AS valid_rows,
        (SELECT COALESCE(SUM(quarantined_rows), 0) FROM quality_scorecard)::text AS quarantined_rows,
        (SELECT COUNT(*) FROM anomalies)::text AS anomalies_flagged,
        (SELECT COUNT(*) FROM anomalies WHERE severity_score >= 75)::text AS high_severity_anomalies,
        (SELECT COUNT(*) FROM auditor_reviews WHERE review_status = 'confirmed_lead')::text AS confirmed_leads,
        (
          SELECT ROUND(PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY pct_of_medicare)::numeric, 1)::text
          FROM drg_benchmarks
          WHERE rate_category = 'commercial' AND pct_of_medicare IS NOT NULL
        ) AS median_pct_of_medicare
    `);

    const topDrgs = await queryRows<{
      ms_drg: string;
      description: string;
      severity_family: string | null;
      severity_tier: string | null;
      relative_weight: number | null;
      benchmark_count: number;
      anomaly_count: number;
      anomaly_density_pct: number;
      median_commercial_rate: number | null;
      median_pct_of_medicare: number | null;
      spend_proxy: number;
    }>(`
      WITH bm AS (
        SELECT
          ms_drg,
          COUNT(*)::int AS benchmark_count,
          PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY normalized_dollars_per_case) AS median_commercial_rate,
          PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY pct_of_medicare) AS median_pct_of_medicare,
          SUM(normalized_dollars_per_case * COALESCE(NULLIF(claim_count_2026, 0), 1)) AS spend_proxy
        FROM drg_benchmarks
        WHERE rate_category = 'commercial'
        GROUP BY ms_drg
      ),
      an AS (
        SELECT ms_drg, COUNT(*)::int AS anomaly_count
        FROM anomalies
        GROUP BY ms_drg
      )
      SELECT
        COALESCE(c.ms_drg, bm.ms_drg) AS ms_drg,
        COALESCE(c.description, 'MS-DRG ' || COALESCE(c.ms_drg, bm.ms_drg)) AS description,
        c.severity_family,
        c.severity_tier,
        c.relative_weight,
        COALESCE(bm.benchmark_count, 0) AS benchmark_count,
        COALESCE(an.anomaly_count, 0) AS anomaly_count,
        CASE
          WHEN COALESCE(bm.benchmark_count, 0) > 0
          THEN ROUND((COALESCE(an.anomaly_count, 0)::numeric * 100.0) / bm.benchmark_count, 1)::float8
          ELSE 0.0
        END AS anomaly_density_pct,
        ROUND(bm.median_commercial_rate::numeric, 2)::float8 AS median_commercial_rate,
        ROUND(bm.median_pct_of_medicare::numeric, 1)::float8 AS median_pct_of_medicare,
        ROUND(COALESCE(bm.spend_proxy, 0)::numeric, 2)::float8 AS spend_proxy
      FROM drg_catalog c
      FULL OUTER JOIN bm ON c.ms_drg = bm.ms_drg
      LEFT JOIN an ON COALESCE(c.ms_drg, bm.ms_drg) = an.ms_drg
      ORDER BY
        COALESCE(bm.spend_proxy, 0) DESC,
        COALESCE(an.anomaly_count, 0) DESC,
        COALESCE(c.ms_drg, bm.ms_drg) ASC
      LIMIT 20
    `);

    const heatmapRows = await queryRows<{
      hospital_anon_id: string;
      state: string | null;
      ms_drg: string;
      median_pct_of_medicare: number | null;
      median_wage_adj_dollars: number | null;
    }>(`
      WITH top_codes AS (
        SELECT ms_drg
        FROM drg_benchmarks
        WHERE rate_category = 'commercial'
        GROUP BY ms_drg
        ORDER BY COUNT(*) DESC, ms_drg ASC
        LIMIT 10
      )
      SELECT
        b.hospital_anon_id,
        h.state,
        b.ms_drg,
        ROUND((PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY b.pct_of_medicare))::numeric, 1)::float8 AS median_pct_of_medicare,
        ROUND((PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY b.wage_adj_dollars))::numeric, 2)::float8 AS median_wage_adj_dollars
      FROM drg_benchmarks b
      INNER JOIN top_codes t ON b.ms_drg = t.ms_drg
      LEFT JOIN hospitals_anon h ON b.hospital_anon_id = h.hospital_anon_id
      WHERE b.rate_category = 'commercial'
      GROUP BY b.hospital_anon_id, h.state, b.ms_drg
      ORDER BY b.hospital_anon_id ASC, b.ms_drg ASC
    `);

    const anomalyBreakdown = await queryRows<{ anomaly_type: string; count: number }>(`
      SELECT anomaly_type, COUNT(*)::int AS count
      FROM anomalies
      GROUP BY anomaly_type
      ORDER BY count DESC
    `);

    const topLeads = await queryRows<{
      id: string;
      hospital_anon_id: string;
      state: string | null;
      ms_drg: string;
      drg_description: string;
      payer_name: string | null;
      anomaly_type: string;
      severity_score: number;
      ml_anomaly_score: number | null;
      conversion_method: string | null;
      pct_of_medicare: number | null;
      normalized_dollars_per_case: number | null;
      explanation_text: string;
    }>(`
      SELECT
        a.id,
        a.hospital_anon_id,
        h.state,
        a.ms_drg,
        COALESCE(c.description, 'MS-DRG ' || a.ms_drg) AS drg_description,
        a.payer_name,
        a.anomaly_type,
        a.severity_score,
        a.ml_anomaly_score,
        a.math_trace_json::jsonb ->> 'conversion_method' AS conversion_method,
        NULLIF(a.math_trace_json::jsonb ->> 'pct_of_medicare', '')::float8 AS pct_of_medicare,
        NULLIF(a.math_trace_json::jsonb ->> 'normalized_dollars_per_case', '')::float8 AS normalized_dollars_per_case,
        a.explanation_text
      FROM anomalies a
      LEFT JOIN hospitals_anon h ON a.hospital_anon_id = h.hospital_anon_id
      LEFT JOIN drg_catalog c ON a.ms_drg = c.ms_drg
      ORDER BY a.severity_score DESC, a.id ASC
      LIMIT 4
    `);

    return {
      data_source: "postgres" as const,
      data_provenance: "Live Cloud Postgres (Neon / Supabase)",
      kpis: {
        hospitals_analyzed: Number(kpiRow?.hospitals_analyzed ?? 0),
        total_drg_rows: Number(kpiRow?.total_drg_rows ?? 0),
        valid_rows: Number(kpiRow?.valid_rows ?? 0),
        quarantined_rows: Number(kpiRow?.quarantined_rows ?? 0),
        anomalies_flagged: Number(kpiRow?.anomalies_flagged ?? 0),
        high_severity_anomalies: Number(kpiRow?.high_severity_anomalies ?? 0),
        confirmed_leads: Number(kpiRow?.confirmed_leads ?? 0),
        median_pct_of_medicare:
          kpiRow?.median_pct_of_medicare !== null && kpiRow?.median_pct_of_medicare !== undefined
            ? Number(kpiRow.median_pct_of_medicare)
            : null,
      },
      top_drgs: topDrgs,
      heatmap: heatmapRows,
      anomaly_breakdown: anomalyBreakdown,
      top_leads: topLeads,
    };
  },
  ["api-overview"],
  { revalidate: 60, tags: ["analytics"] }
);

export async function GET() {
  try {
    if (!hasDatabaseUrl()) {
      return NextResponse.json(getSnapshotOverview(), {
        headers: { "X-Data-Source": "anonymized-snapshot" },
      });
    }
    const payload = await getCachedOverview();
    return NextResponse.json(payload, { headers: { "X-Data-Source": "postgres" } });
  } catch (err) {
    return handleApiError(err);
  }
}

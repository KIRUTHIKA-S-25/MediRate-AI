import { unstable_cache } from "next/cache";
import { NextResponse } from "next/server";
import { handleApiError } from "@/lib/api-response";
import { hasDatabaseUrl, queryRows } from "@/lib/db";
import { getSnapshotSandbox } from "@/lib/snapshot";

export const dynamic = "force-dynamic";

const getCachedSandboxRows = unstable_cache(
  async () => {
    const benchmarkRows = await queryRows<{
      benchmark_id: string;
      hospital_anon_id: string;
      state: string | null;
      wage_index: number | null;
      ccr: number | null;
      ms_drg: string;
      description: string | null;
      severity_family: string | null;
      severity_tier: string | null;
      gmlos: number | null;
      amlos: number | null;
      payer_name: string;
      plan_name: string | null;
      peer_group: string;
      conversion_method: string | null;
      raw_rate: number | null;
      conversion_multiplier: number | null;
      normalized_dollars_per_case: number;
      gross_charge: number | null;
      estimated_cost: number | null;
      medicare_benchmark: number | null;
      pct_of_medicare: number | null;
      wage_adj_dollars: number | null;
      peer_median: number | null;
      peer_robust_z: number | null;
      median_allowed_2026: number | null;
      p10_allowed_2026: number | null;
      p90_allowed_2026: number | null;
      claim_count_2026: number | null;
      anomaly_id: string | null;
      anomaly_type: string | null;
      severity_score: number | null;
    }>(`
      WITH top_anom AS (
        SELECT DISTINCT ON (hospital_anon_id, ms_drg, payer_name)
          id AS anomaly_id,
          hospital_anon_id,
          ms_drg,
          payer_name,
          anomaly_type,
          severity_score
        FROM anomalies
        ORDER BY hospital_anon_id, ms_drg, payer_name, severity_score DESC
      )
      SELECT
        b.benchmark_id,
        b.hospital_anon_id,
        h.state,
        h.wage_index,
        h.ccr,
        b.ms_drg,
        c.description,
        c.severity_family,
        c.severity_tier,
        c.gmlos,
        c.amlos,
        b.payer_name,
        b.plan_name,
        b.peer_group,
        b.conversion_method,
        b.raw_rate,
        b.conversion_multiplier,
        b.normalized_dollars_per_case,
        b.gross_charge,
        b.estimated_cost,
        b.medicare_benchmark,
        b.pct_of_medicare,
        b.wage_adj_dollars,
        b.peer_median,
        b.peer_robust_z,
        b.median_allowed_2026,
        b.p10_allowed_2026,
        b.p90_allowed_2026,
        b.claim_count_2026,
        a.anomaly_id,
        a.anomaly_type,
        a.severity_score
      FROM drg_benchmarks b
      LEFT JOIN hospitals_anon h ON b.hospital_anon_id = h.hospital_anon_id
      LEFT JOIN drg_catalog c ON b.ms_drg = c.ms_drg
      LEFT JOIN top_anom a
        ON b.hospital_anon_id = a.hospital_anon_id
       AND b.ms_drg = a.ms_drg
       AND b.payer_name = a.payer_name
      WHERE b.rate_category = 'commercial'
      ORDER BY b.ms_drg ASC, b.hospital_anon_id ASC, b.payer_name ASC
    `);

    const severityInversions = await queryRows<{
      hospital_anon_id: string;
      ms_drg: string;
      payer_name: string;
    }>(`
      SELECT DISTINCT hospital_anon_id, ms_drg, payer_name
      FROM anomalies
      WHERE anomaly_type = 'DRG_SEVERITY_INVERSION'
    `);

    const inversionKeys = new Set(
      severityInversions.map((r) => `${r.hospital_anon_id}|${r.ms_drg}|${r.payer_name}`)
    );

    return {
      rows: benchmarkRows.map((r) => ({
        ...r,
        is_inverted: inversionKeys.has(`${r.hospital_anon_id}|${r.ms_drg}|${r.payer_name}`),
      })),
    };
  },
  ["api-sandbox"],
  { revalidate: 60, tags: ["analytics"] }
);

export async function GET() {
  try {
    if (!hasDatabaseUrl()) {
      return NextResponse.json(getSnapshotSandbox(), {
        headers: { "X-Data-Source": "anonymized-snapshot" },
      });
    }
    const payload = await getCachedSandboxRows();
    return NextResponse.json(payload);
  } catch (err) {
    return handleApiError(err);
  }
}

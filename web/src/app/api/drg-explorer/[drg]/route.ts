import { unstable_cache } from "next/cache";
import { NextRequest, NextResponse } from "next/server";
import { handleApiError } from "@/lib/api-response";
import { hasDatabaseUrl, queryRows } from "@/lib/db";
import { DrgParamSchema } from "@/lib/schemas";
import { getSnapshotDrgExplorer } from "@/lib/snapshot";

export const dynamic = "force-dynamic";

const getCachedDrgExplorer = unstable_cache(
  async (drg: string) => {

    const [catalog] = await queryRows<{
      ms_drg: string;
      description: string;
      mdc: string | null;
      relative_weight: number | null;
      gmlos: number | null;
      amlos: number | null;
      severity_family: string | null;
      severity_tier: string | null;
    }>(
      `
      SELECT ms_drg, description, mdc, relative_weight, gmlos, amlos, severity_family, severity_tier
      FROM drg_catalog
      WHERE ms_drg = $1
      `,
      [drg]
    );

    const peerDistribution = await queryRows<{
      benchmark_id: string;
      hospital_anon_id: string;
      state: string | null;
      teaching_status: string | null;
      payer_name: string;
      plan_name: string | null;
      rate_category: string;
      peer_group: string;
      normalized_dollars_per_case: number;
      conversion_method: string | null;
      raw_rate: number | null;
      conversion_multiplier: number | null;
      wage_adj_dollars: number | null;
      medicare_benchmark: number | null;
      pct_of_medicare: number | null;
      peer_median: number | null;
      peer_mad: number | null;
      peer_robust_z: number | null;
      gross_charge: number | null;
      cash_price: number | null;
      estimated_cost: number | null;
    }>(
      `
      SELECT
        b.benchmark_id,
        b.hospital_anon_id,
        h.state,
        h.teaching_status,
        b.payer_name,
        b.plan_name,
        b.rate_category,
        b.peer_group,
        b.normalized_dollars_per_case,
        b.conversion_method,
        b.raw_rate,
        b.conversion_multiplier,
        b.wage_adj_dollars,
        b.medicare_benchmark,
        b.pct_of_medicare,
        b.peer_median,
        b.peer_mad,
        b.peer_robust_z,
        b.gross_charge,
        b.cash_price,
        b.estimated_cost
      FROM drg_benchmarks b
      LEFT JOIN hospitals_anon h ON b.hospital_anon_id = h.hospital_anon_id
      WHERE b.ms_drg = $1
      ORDER BY b.rate_category ASC, b.wage_adj_dollars ASC
      `,
      [drg]
    );

    const severityFamily = catalog?.severity_family ?? null;
    const severityChain = severityFamily
      ? await queryRows<{
          hospital_anon_id: string;
          payer_name: string;
          plan_name: string | null;
          ms_drg: string;
          severity_tier: string | null;
          normalized_dollars_per_case: number;
          conversion_method: string | null;
          is_inverted: boolean;
        }>(
          `
          WITH fam_codes AS (
            SELECT ms_drg, severity_tier
            FROM drg_catalog
            WHERE severity_family = $1
          ),
          inv AS (
            SELECT DISTINCT hospital_anon_id, ms_drg, payer_name
            FROM anomalies
            WHERE anomaly_type = 'DRG_SEVERITY_INVERSION'
          )
          SELECT
            b.hospital_anon_id,
            b.payer_name,
            b.plan_name,
            b.ms_drg,
            fc.severity_tier,
            b.normalized_dollars_per_case,
            b.conversion_method,
            (inv.ms_drg IS NOT NULL) AS is_inverted
          FROM drg_benchmarks b
          INNER JOIN fam_codes fc ON b.ms_drg = fc.ms_drg
          LEFT JOIN inv
            ON b.hospital_anon_id = inv.hospital_anon_id
           AND b.ms_drg = inv.ms_drg
           AND b.payer_name = inv.payer_name
          WHERE b.rate_category = 'commercial'
          ORDER BY b.hospital_anon_id ASC, b.payer_name ASC, b.ms_drg ASC
          `,
          [severityFamily]
        )
      : [];

    const paidVsContracted = await queryRows<{
      hospital_anon_id: string;
      payer_name: string;
      conversion_method: string | null;
      normalized_dollars_per_case: number;
      median_allowed_2026: number;
      p10_allowed_2026: number | null;
      p90_allowed_2026: number | null;
      claim_count_2026: number | null;
    }>(
      `
      SELECT
        hospital_anon_id,
        payer_name,
        conversion_method,
        normalized_dollars_per_case,
        median_allowed_2026,
        p10_allowed_2026,
        p90_allowed_2026,
        claim_count_2026
      FROM drg_benchmarks
      WHERE ms_drg = $1
        AND rate_category = 'commercial'
        AND median_allowed_2026 IS NOT NULL
      ORDER BY COALESCE(claim_count_2026, 0) DESC, hospital_anon_id ASC
      `,
      [drg]
    );

    const availableDrgs = await queryRows<{ ms_drg: string; description: string }>(
      `
      SELECT DISTINCT b.ms_drg, COALESCE(c.description, 'MS-DRG ' || b.ms_drg) AS description
      FROM drg_benchmarks b
      LEFT JOIN drg_catalog c ON b.ms_drg = c.ms_drg
      ORDER BY b.ms_drg ASC
      `
    );

    return {
      drg,
      catalog: catalog ?? null,
      available_drgs: availableDrgs,
      peer_distribution: peerDistribution,
      severity_chain: severityChain,
      paid_vs_contracted: paidVsContracted,
    };
  },
  ["api-drg-explorer"],
  { revalidate: 60, tags: ["analytics"] }
);

export async function GET(
  _request: NextRequest,
  context: { params: Promise<{ drg: string }> }
) {
  try {
    const rawParams = await context.params;
    const { drg } = DrgParamSchema.parse(rawParams);
    if (!hasDatabaseUrl()) {
      return NextResponse.json(getSnapshotDrgExplorer(drg), {
        headers: { "X-Data-Source": "anonymized-snapshot" },
      });
    }
    const payload = await getCachedDrgExplorer(drg);
    return NextResponse.json(payload);
  } catch (err) {
    return handleApiError(err);
  }
}

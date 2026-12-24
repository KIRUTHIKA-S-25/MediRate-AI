import { unstable_cache } from "next/cache";
import { NextResponse } from "next/server";
import { handleApiError } from "@/lib/api-response";
import { hasDatabaseUrl, queryRows } from "@/lib/db";
import { parseJsonRecord } from "@/lib/schemas";
import { getSnapshotQuality } from "@/lib/snapshot";

export const dynamic = "force-dynamic";

const getCachedQualityScorecard = unstable_cache(
  async () => {
    const rows = await queryRows<{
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
    }>(`
      SELECT
        hospital_anon_id,
        state,
        hospital_type,
        schema_formats,
        total_drg_rows,
        valid_rows,
        quarantined_rows,
        pct_valid,
        ghost_rate_pct,
        apr_drg_mixup_pct,
        missing_field_pct,
        paid_integrity_error_pct,
        pct_with_2026_allowed,
        conversion_method_mix_json
      FROM quality_scorecard
      ORDER BY hospital_anon_id ASC
    `);

    const items = rows.map((r) => ({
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
  },
  ["api-quality"],
  { revalidate: 60, tags: ["analytics"] }
);

export async function GET() {
  try {
    if (!hasDatabaseUrl()) {
      return NextResponse.json(getSnapshotQuality(), {
        headers: { "X-Data-Source": "anonymized-snapshot" },
      });
    }
    const payload = await getCachedQualityScorecard();
    return NextResponse.json(payload);
  } catch (err) {
    return handleApiError(err);
  }
}

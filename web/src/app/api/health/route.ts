import { NextResponse } from "next/server";
import { handleApiError } from "@/lib/api-response";
import { hasDatabaseUrl, queryRows } from "@/lib/db";
import { getSnapshotHealth } from "@/lib/snapshot";

export const dynamic = "force-dynamic";

export async function GET() {
  try {
    if (!hasDatabaseUrl()) {
      return NextResponse.json(getSnapshotHealth(), {
        headers: { "X-Data-Source": "anonymized-snapshot" },
      });
    }
    const [counts] = await queryRows<{
      hospitals_anon: string;
      drg_catalog: string;
      drg_benchmarks: string;
      anomalies: string;
      quality_scorecard: string;
      auditor_reviews: string;
    }>(`
      SELECT
        (SELECT COUNT(*) FROM hospitals_anon)::text AS hospitals_anon,
        (SELECT COUNT(*) FROM drg_catalog)::text AS drg_catalog,
        (SELECT COUNT(*) FROM drg_benchmarks)::text AS drg_benchmarks,
        (SELECT COUNT(*) FROM anomalies)::text AS anomalies,
        (SELECT COUNT(*) FROM quality_scorecard)::text AS quality_scorecard,
        (SELECT COUNT(*) FROM auditor_reviews)::text AS auditor_reviews
    `);

    return NextResponse.json({
      status: "ok",
      database: "connected",
      counts: {
        hospitals_anon: Number(counts?.hospitals_anon ?? 0),
        drg_catalog: Number(counts?.drg_catalog ?? 0),
        drg_benchmarks: Number(counts?.drg_benchmarks ?? 0),
        anomalies: Number(counts?.anomalies ?? 0),
        quality_scorecard: Number(counts?.quality_scorecard ?? 0),
        auditor_reviews: Number(counts?.auditor_reviews ?? 0),
      },
      timestamp: new Date().toISOString(),
    });
  } catch (err) {
    return handleApiError(err);
  }
}

import { unstable_cache } from "next/cache";
import { NextRequest, NextResponse } from "next/server";
import { handleApiError } from "@/lib/api-response";
import { hasDatabaseUrl, queryRows } from "@/lib/db";
import { AnomaliesQuerySchema, parseMathTrace } from "@/lib/schemas";
import { getSnapshotAnomalies } from "@/lib/snapshot";

export const dynamic = "force-dynamic";

const getCachedAnomalyFacets = unstable_cache(
  async () => {
    const [facetDrgs, facetHospitals, facetPeerGroups, facetTypes, facetMethods] = await Promise.all([
      queryRows<{ val: string }>(`SELECT DISTINCT ms_drg AS val FROM anomalies ORDER BY ms_drg`),
      queryRows<{ val: string }>(`SELECT DISTINCT hospital_anon_id AS val FROM anomalies ORDER BY hospital_anon_id`),
      queryRows<{ val: string }>(
        `SELECT DISTINCT peer_group AS val FROM anomalies WHERE peer_group IS NOT NULL ORDER BY peer_group`
      ),
      queryRows<{ val: string }>(`SELECT DISTINCT anomaly_type AS val FROM anomalies ORDER BY anomaly_type`),
      queryRows<{ val: string }>(
        `SELECT DISTINCT math_trace_json::jsonb ->> 'conversion_method' AS val FROM anomalies WHERE math_trace_json IS NOT NULL ORDER BY val`
      ),
    ]);
    return {
      drgs: facetDrgs.map((r) => r.val),
      hospitals: facetHospitals.map((r) => r.val),
      peer_groups: facetPeerGroups.map((r) => r.val),
      anomaly_types: facetTypes.map((r) => r.val),
      conversion_methods: facetMethods.map((r) => r.val).filter(Boolean),
    };
  },
  ["api-anomalies-facets"],
  { revalidate: 60, tags: ["analytics"] }
);

export async function GET(request: NextRequest) {
  try {
    const sp = request.nextUrl.searchParams;
    const parsed = AnomaliesQuerySchema.parse({
      drg: sp.get("drg") || undefined,
      hospital: sp.get("hospital") || undefined,
      peer_group: sp.get("peer_group") || undefined,
      anomaly_type: sp.get("anomaly_type") || undefined,
      conversion_method: sp.get("conversion_method") || undefined,
      review_status: sp.get("review_status") || undefined,
      min_severity: sp.get("min_severity") ?? 0,
      min_stability: sp.get("min_stability") || undefined,
      page: sp.get("page") ?? 1,
      page_size: sp.get("page_size") ?? 25,
    });

    if (!hasDatabaseUrl()) {
      return NextResponse.json(getSnapshotAnomalies(parsed), {
        headers: { "X-Data-Source": "anonymized-snapshot" },
      });
    }

    const conditions: string[] = ["a.severity_score >= $1"];
    const params: unknown[] = [parsed.min_severity];
    let idx = 2;

    if (parsed.drg) {
      const drgList = parsed.drg
        .split(",")
        .map((d) => d.trim().padStart(3, "0"))
        .filter(Boolean);
      if (drgList.length === 1) {
        conditions.push(`a.ms_drg = $${idx++}`);
        params.push(drgList[0]);
      } else if (drgList.length > 1) {
        conditions.push(`a.ms_drg = ANY($${idx++}::text[])`);
        params.push(drgList);
      }
    }
    if (parsed.hospital) {
      conditions.push(`a.hospital_anon_id = $${idx++}`);
      params.push(parsed.hospital);
    }
    if (parsed.peer_group) {
      conditions.push(`a.peer_group = $${idx++}`);
      params.push(parsed.peer_group);
    }
    if (parsed.anomaly_type) {
      const typeList = parsed.anomaly_type
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);
      if (typeList.length === 1) {
        conditions.push(`a.anomaly_type = $${idx++}`);
        params.push(typeList[0]);
      } else if (typeList.length > 1) {
        conditions.push(`a.anomaly_type = ANY($${idx++}::text[])`);
        params.push(typeList);
      }
    }
    if (parsed.conversion_method) {
      conditions.push(`COALESCE(a.math_trace_json::jsonb ->> 'conversion_method', '') = $${idx++}`);
      params.push(parsed.conversion_method);
    }
    if (parsed.review_status) {
      conditions.push(`COALESCE(ar.review_status, 'unreviewed') = $${idx++}`);
      params.push(parsed.review_status);
    }
    if (parsed.min_stability !== undefined) {
      conditions.push(`COALESCE(a.sensitivity_stability_score, 1.0) >= $${idx++}`);
      params.push(parsed.min_stability);
    }

    const whereSql = conditions.join(" AND ");
    const [countRow] = await queryRows<{ total: string }>(
      `
      SELECT COUNT(*)::text AS total
      FROM anomalies a
      LEFT JOIN auditor_reviews ar ON a.id = ar.anomaly_id
      WHERE ${whereSql}
      `,
      params
    );
    const total = Number(countRow?.total ?? 0);
    const offset = (parsed.page - 1) * parsed.page_size;

    const rows = await queryRows<{
      id: string;
      hospital_anon_id: string;
      state: string | null;
      teaching_status: string | null;
      ms_drg: string;
      drg_description: string | null;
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
      review_status: string;
      auditor_note: string | null;
      updated_at: string | null;
    }>(
      `
      SELECT
        a.id,
        a.hospital_anon_id,
        h.state,
        h.teaching_status,
        a.ms_drg,
        c.description AS drg_description,
        a.peer_group,
        a.payer_name,
        a.plan_name,
        a.anomaly_type,
        a.severity_score,
        a.ml_anomaly_score,
        a.sensitivity_stability_score,
        a.explanation_text,
        a.root_cause_hypothesis,
        a.math_trace_json,
        COALESCE(ar.review_status, 'unreviewed') AS review_status,
        ar.auditor_note,
        ar.updated_at::text AS updated_at
      FROM anomalies a
      LEFT JOIN hospitals_anon h ON a.hospital_anon_id = h.hospital_anon_id
      LEFT JOIN drg_catalog c ON a.ms_drg = c.ms_drg
      LEFT JOIN auditor_reviews ar ON a.id = ar.anomaly_id
      WHERE ${whereSql}
      ORDER BY a.severity_score DESC, a.id ASC
      LIMIT $${idx++} OFFSET $${idx++}
      `,
      [...params, parsed.page_size, offset]
    );

    const facets = await getCachedAnomalyFacets();

    return NextResponse.json({
      items: rows.map((r) => ({
        ...r,
        math_trace: parseMathTrace(r.math_trace_json),
      })),
      pagination: {
        total,
        page: parsed.page,
        page_size: parsed.page_size,
        total_pages: Math.max(1, Math.ceil(total / parsed.page_size)),
      },
      facets,
    });
  } catch (err) {
    return handleApiError(err);
  }
}

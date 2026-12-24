import { revalidateTag } from "next/cache";
import { NextRequest, NextResponse } from "next/server";
import { handleApiError } from "@/lib/api-response";
import { hasDatabaseUrl, queryRows } from "@/lib/db";
import { AnomalyIdParamSchema, ReviewPatchSchema } from "@/lib/schemas";
import { patchSnapshotReview } from "@/lib/snapshot";

export const dynamic = "force-dynamic";

export async function PATCH(
  request: NextRequest,
  context: { params: Promise<{ anomalyId: string }> }
) {
  try {
    const rawParams = await context.params;
    const { anomalyId } = AnomalyIdParamSchema.parse(rawParams);
    const body = await request.json();
    const parsed = ReviewPatchSchema.parse(body);

    if (!hasDatabaseUrl()) {
      const saved = patchSnapshotReview(anomalyId, parsed.review_status, parsed.auditor_note);
      if (!saved) {
        return NextResponse.json(
          { error: `Anomaly '${anomalyId}' not found` },
          { status: 404 }
        );
      }
      return NextResponse.json({ review: saved, persisted: "memory_session" });
    }

    const existing = await queryRows<{ id: string }>(
      `SELECT id FROM anomalies WHERE id = $1`,
      [anomalyId]
    );
    if (existing.length === 0) {
      return NextResponse.json(
        { error: `Anomaly '${anomalyId}' not found` },
        { status: 404 }
      );
    }

    const [saved] = await queryRows<{
      anomaly_id: string;
      review_status: string;
      auditor_note: string | null;
      updated_at: string;
    }>(
      `
      INSERT INTO auditor_reviews (anomaly_id, review_status, auditor_note, updated_at)
      VALUES ($1, $2, $3, NOW())
      ON CONFLICT (anomaly_id) DO UPDATE SET
        review_status = EXCLUDED.review_status,
        auditor_note = EXCLUDED.auditor_note,
        updated_at = NOW()
      RETURNING anomaly_id, review_status, auditor_note, updated_at::text AS updated_at
      `,
      [anomalyId, parsed.review_status, parsed.auditor_note]
    );

    revalidateTag("analytics");
    return NextResponse.json({ review: saved });
  } catch (err) {
    return handleApiError(err);
  }
}

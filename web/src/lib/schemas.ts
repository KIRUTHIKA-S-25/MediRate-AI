import { z } from "zod";

export const REVIEW_STATUSES = [
  "unreviewed",
  "investigating",
  "false_positive",
  "confirmed_lead",
] as const;

export type ReviewStatus = (typeof REVIEW_STATUSES)[number];

export const AnomaliesQuerySchema = z.object({
  drg: z.string().trim().max(32).optional(),
  hospital: z.string().trim().max(32).optional(),
  peer_group: z.string().trim().max(256).optional(),
  anomaly_type: z.string().trim().max(200).optional(),
  conversion_method: z.string().trim().max(64).optional(),
  review_status: z.enum(REVIEW_STATUSES).optional(),
  min_severity: z.coerce.number().min(0).max(100).default(0),
  min_stability: z.coerce.number().min(0).max(1).optional(),
  page: z.coerce.number().int().min(1).default(1),
  page_size: z.coerce.number().int().min(1).max(100).default(25),
});

export const DrgParamSchema = z.object({
  drg: z
    .string()
    .trim()
    .regex(/^\d{1,3}$/, "MS-DRG must be a 1 to 3 digit numeric code")
    .transform((v) => v.padStart(3, "0")),
});

export const ReviewPatchSchema = z.object({
  review_status: z.enum(REVIEW_STATUSES),
  auditor_note: z.string().trim().max(2000).optional().default(""),
});

export const AnomalyIdParamSchema = z.object({
  anomalyId: z.string().trim().min(1).max(128),
});

export interface MathTrace {
  detection_method?: string | null;
  confidence_boosted?: boolean;
  conversion_method?: string | null;
  conversion_multiplier?: number | null;
  conversion_formula?: string | null;
  assumption_note?: string | null;
  normalized_dollars_per_case?: number | null;
  sensitivity_low_rate?: number | null;
  sensitivity_high_rate?: number | null;
  wage_adj_dollars?: number | null;
  wage_adjusted_peer_median?: number | null;
  medicare_benchmark?: number | null;
  pct_of_medicare?: number | null;
  peer_robust_z?: number | null;
  ml_anomaly_score?: number | null;
  disclaimer?: string | null;
}

export function parseMathTrace(raw: string | null | undefined): MathTrace {
  if (!raw) return {};
  try {
    return JSON.parse(raw) as MathTrace;
  } catch {
    return {};
  }
}

export function parseJsonRecord(raw: string | null | undefined): Record<string, number> {
  if (!raw) return {};
  try {
    return JSON.parse(raw) as Record<string, number>;
  } catch {
    return {};
  }
}

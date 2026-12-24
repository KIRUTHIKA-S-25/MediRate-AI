"""Multi-signal MS-DRG payment anomaly detector with false-positive controls and IsolationForest."""

from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, Field
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

from config.settings import get_settings
from src.anomalies.explainer import LEAD_DISCLAIMER, build_anomaly_explanation
from src.db.schema import bulk_insert_tuples, get_connection, initialize_database

CONVERSION_METHOD_CODE: dict[str, float] = {
    "CASE_RATE": 0.0,
    "PER_DIEM_X_GMLOS": 1.0,
    "PCT_OF_CHARGES": 2.0,
    "ESTIMATED_ALLOWED": 3.0,
}

FALLBACK_SEVERITY_FAMILIES: dict[str, tuple[str, int]] = {
    "064": ("064-066", 3),
    "065": ("064-066", 2),
    "066": ("064-066", 1),
    "291": ("291-293", 3),
    "292": ("291-293", 2),
    "293": ("291-293", 1),
    "469": ("469-470", 3),
    "470": ("469-470", 1),
    "871": ("871-872", 3),
    "872": ("871-872", 1),
}


class AnomalyDetectionSummary(BaseModel):
    """Telemetry summary returned by detect_anomalies."""

    target_drgs_evaluated: list[str] = Field(default_factory=list)
    total_anomalies_flagged: int = 0
    confidence_boosted_count: int = 0
    by_anomaly_type: dict[str, int] = Field(default_factory=dict)
    by_severity_tier: dict[str, int] = Field(default_factory=dict)


def select_target_drgs(conn: Any, top_n: int = 20) -> set[str]:
    """Return high-impact DRGs: core target DRGs + top 15-20 cohort DRGs by Medicare spend/discharges."""
    settings = get_settings()
    targets: set[str] = set(settings.primary_target_drgs) | {
        item.ms_drg for item in settings.target_drg_catalog
    }

    for (drg,) in conn.execute(
        "SELECT ms_drg FROM dim_drg_reference WHERE is_target_drg = TRUE"
    ).fetchall():
        targets.add(drg)

    for (drg,) in conn.execute(
        """
        SELECT m.ms_drg
        FROM dim_medicare_provider_drg m
        LEFT JOIN dim_hospitals h ON m.provider_ccn = h.ccn
        GROUP BY m.ms_drg
        ORDER BY SUM(COALESCE(m.discharges, 0) * COALESCE(m.avg_medicare_payments, 0)) DESC,
                 SUM(COALESCE(m.discharges, 0)) DESC
        LIMIT ?
        """,
        [top_n],
    ).fetchall():
        targets.add(drg)

    for (drg,) in conn.execute(
        """
        SELECT m.ms_drg
        FROM dim_medicare_provider_drg m
        GROUP BY m.ms_drg
        ORDER BY SUM(COALESCE(m.discharges, 0)) DESC, m.ms_drg ASC
        LIMIT ?
        """,
        [top_n],
    ).fetchall():
        targets.add(drg)

    if targets:
        placeholders = ",".join("?" for _ in targets)
        for (sib,) in conn.execute(
            f"""
            SELECT ms_drg
            FROM dim_drg_reference
            WHERE severity_family IN (
                SELECT DISTINCT severity_family
                FROM dim_drg_reference
                WHERE ms_drg IN ({placeholders})
                  AND severity_family IS NOT NULL
            )
            """,
            sorted(targets),
        ).fetchall():
            targets.add(sib)

    return targets


def _severity_tier_from_score(score: float) -> str:
    if score >= 75.0:
        return "High"
    if score >= 45.0:
        return "Medium"
    if score >= 20.0:
        return "Low"
    return "Info"


def _compute_exposure(
    rate: float,
    peer_median: float | None,
    medicare_expected: float | None,
    claim_count: int | None,
) -> tuple[float | None, float | None]:
    claims = float(claim_count) if (claim_count is not None and claim_count > 0) else 1.0
    exp_peer = (
        round(max(0.0, rate - float(peer_median)) * claims, 2)
        if peer_median is not None
        else None
    )
    exp_mc = (
        round(max(0.0, rate - 1.5 * float(medicare_expected)) * claims, 2)
        if medicare_expected is not None
        else None
    )
    return exp_peer, exp_mc


def detect_anomalies(
    db_path: Path | str | None = None,
    *,
    target_drgs: set[str] | None = None,
    top_n_cohort_drgs: int = 20,
    min_peer_group_size: int | None = None,
    mad_z_threshold: float | None = None,
    materiality_dollar_gap: float | None = None,
    contamination: float | None = None,
) -> AnomalyDetectionSummary:
    """Run all 5 complementary detectors on benchmarked DRG rates and write fact_anomalies."""
    initialize_database(db_path)
    settings = get_settings()
    cfg = settings.anomalies

    min_peers = min_peer_group_size if min_peer_group_size is not None else cfg.min_peer_group_size
    z_thresh = mad_z_threshold if mad_z_threshold is not None else cfg.mad_z_threshold
    min_gap = materiality_dollar_gap if materiality_dollar_gap is not None else cfg.materiality_dollar_gap
    iso_contam = contamination if contamination is not None else cfg.isolation_forest_contamination

    conn = get_connection(db_path)
    summary = AnomalyDetectionSummary()
    try:
        active_targets = (
            set(target_drgs)
            if target_drgs is not None
            else select_target_drgs(conn, top_n=top_n_cohort_drgs)
        )

        # Fetch benchmarked commercial + cash rows joined with normalized fields, hospital metadata & DRG family
        rows = conn.execute(
            """
            SELECT
                b.benchmark_id,
                b.rate_id,
                b.hospital_id,
                h.hospital_anon_id,
                h.ccr,
                b.ms_drg,
                b.payer_name,
                b.rate_category,
                b.peer_group_key,
                b.peer_group_size,
                b.normalized_case_rate,
                b.medicare_expected_payment,
                b.pct_of_medicare,
                b.markup_over_cost,
                b.wage_adjusted_rate,
                b.peer_median_rate,
                b.wage_adjusted_peer_median,
                b.peer_robust_z,
                f.plan_name,
                f.conversion_method,
                f.gross_charge,
                f.discounted_cash_price,
                f.estimated_cost,
                f.median_allowed_amount,
                f.allowed_p10,
                f.allowed_p90,
                f.claim_count,
                f.charge_to_allowed_ratio,
                f.is_excluded_from_median,
                d.severity_family,
                d.severity_rank
            FROM fact_drg_benchmarks b
            INNER JOIN dim_hospitals h ON b.hospital_id = h.hospital_id
            LEFT JOIN fact_drg_rates_normalized f ON b.rate_id = f.rate_id
            LEFT JOIN dim_drg_reference d ON b.ms_drg = d.ms_drg
            WHERE b.normalized_case_rate IS NOT NULL
              AND b.normalized_case_rate > 0
              AND COALESCE(f.is_excluded_from_median, FALSE) = FALSE
            """
        ).fetchall()

        col_names = [
            "benchmark_id", "rate_id", "hospital_id", "hospital_anon_id", "ccr",
            "ms_drg", "payer_name", "rate_category", "peer_group_key", "peer_group_size",
            "normalized_case_rate", "medicare_expected_payment", "pct_of_medicare",
            "markup_over_cost", "wage_adjusted_rate", "peer_median_rate",
            "wage_adjusted_peer_median", "peer_robust_z", "plan_name", "conversion_method",
            "gross_charge", "discounted_cash_price", "estimated_cost",
            "median_allowed_amount", "allowed_p10", "allowed_p90", "claim_count",
            "charge_to_allowed_ratio", "is_excluded_from_median", "severity_family", "severity_rank",
        ]
        records = [
            dict(zip(col_names, r))
            for r in rows
            if (not active_targets or r[5] in active_targets)
        ]

        summary.target_drgs_evaluated = sorted({r["ms_drg"] for r in records})

        if not records:
            conn.execute("DELETE FROM fact_anomalies")
            return summary

        # Precompute cell counts, hospital commercial medians, and peer gross medians
        cell_counts: dict[tuple[str, str, str], int] = defaultdict(int)
        hosp_drg_comm_rates: dict[tuple[str, str], list[float]] = defaultdict(list)
        peer_gross_values: dict[tuple[str, str], list[float]] = defaultdict(list)
        overall_gross_values: dict[str, list[float]] = defaultdict(list)

        for r in records:
            cell_counts[(r["peer_group_key"], r["ms_drg"], r["rate_category"])] += 1
            if r["rate_category"] == "commercial":
                hosp_drg_comm_rates[(r["hospital_id"], r["ms_drg"])].append(float(r["normalized_case_rate"]))
                if r["gross_charge"] is not None and r["gross_charge"] > 0:
                    peer_gross_values[(r["peer_group_key"], r["ms_drg"])].append(float(r["gross_charge"]))
                    overall_gross_values[r["ms_drg"]].append(float(r["gross_charge"]))

        hosp_drg_comm_median = {
            k: float(np.median(v)) for k, v in hosp_drg_comm_rates.items()
        }
        peer_gross_median = {
            k: float(np.median(v)) for k, v in peer_gross_values.items() if len(v) >= min_peers
        }
        overall_gross_median = {
            k: float(np.median(v)) for k, v in overall_gross_values.items() if len(v) >= min_peers
        }

        # Track candidate anomalies keyed by (rate_id, anomaly_type)
        candidates: dict[tuple[str, str], dict[str, Any]] = {}

        def _register(
            rec: dict[str, Any],
            anomaly_type: str,
            detection_method: str,
            severity_score: float,
            extra_ctx: dict[str, Any] | None = None,
        ) -> None:
            key = (rec["rate_id"], anomaly_type)
            ctx = dict(rec)
            if extra_ctx:
                ctx.update(extra_ctx)
            ctx["anomaly_type"] = anomaly_type
            ctx["detection_method"] = detection_method
            ctx["severity_score"] = round(min(100.0, max(1.0, severity_score)), 2)
            if key not in candidates or ctx["severity_score"] > candidates[key]["severity_score"]:
                candidates[key] = ctx

        # ------------------------------------------------------------------
        # Detector 1: Peer-Adjusted Rate Outlier (Statistical)
        # ------------------------------------------------------------------
        for r in records:
            cell_n = cell_counts[(r["peer_group_key"], r["ms_drg"], r["rate_category"])]
            if r["peer_group_size"] < min_peers or cell_n < min_peers:
                continue
            z = r["peer_robust_z"]
            wadj = r["wage_adjusted_rate"]
            pmed = r["wage_adjusted_peer_median"]
            if z is None or wadj is None or pmed is None:
                continue
            dollar_gap = abs(float(wadj) - float(pmed))
            if abs(float(z)) > z_thresh and dollar_gap >= min_gap:
                atype = "PEER_RATE_OUTLIER_HIGH" if z > 0 else "PEER_RATE_OUTLIER_LOW"
                score = min(95.0, 45.0 + min(abs(float(z)) - z_thresh, 10.0) * 5.0)
                _register(r, atype, "PEER_ROBUST_Z", score)

        # ------------------------------------------------------------------
        # Detector 2: DRG Severity / Clinical Coherence Inversion
        # ------------------------------------------------------------------
        sev_groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
        for r in records:
            if r["rate_category"] != "commercial":
                continue
            fam = r["severity_family"]
            rank = r["severity_rank"]
            if not fam or rank is None:
                fam_fb, rank_fb = FALLBACK_SEVERITY_FAMILIES.get(r["ms_drg"], (None, None))
                fam = fam or fam_fb
                rank = rank if rank is not None else rank_fb
            if fam and rank is not None:
                sev_groups[(r["hospital_id"], r["payer_name"], str(r["plan_name"] or ""), fam)].append(
                    {**r, "_sev_family": fam, "_sev_rank": int(rank)}
                )

        for grp in sev_groups.values():
            if len(grp) < 2:
                continue
            for hi in grp:
                worst_low: dict[str, Any] | None = None
                for lo in grp:
                    if hi["_sev_rank"] > lo["_sev_rank"] and hi["normalized_case_rate"] < lo["normalized_case_rate"]:
                        if worst_low is None or lo["normalized_case_rate"] > worst_low["normalized_case_rate"]:
                            worst_low = lo
                if worst_low is not None:
                    gap_pct = (worst_low["normalized_case_rate"] - hi["normalized_case_rate"]) / worst_low["normalized_case_rate"]
                    score = min(95.0, 60.0 + gap_pct * 80.0)
                    _register(
                        hi,
                        "DRG_SEVERITY_INVERSION",
                        "SEVERITY_LADDER_CHECK",
                        score,
                        {
                            "inverted_against_drg": worst_low["ms_drg"],
                            "inverted_against_rate": worst_low["normalized_case_rate"],
                        },
                    )

        # ------------------------------------------------------------------
        # Detector 3: Charge / Cost Disconnect & Price Hierarchy Violations
        # ------------------------------------------------------------------
        for r in records:
            rate = float(r["normalized_case_rate"])
            gross = r["gross_charge"]
            if r["rate_category"] == "commercial":
                if gross is not None and gross > 0 and rate > float(gross):
                    score = min(95.0, 70.0 + ((rate - float(gross)) / float(gross)) * 40.0)
                    _register(r, "NEGOTIATED_EXCEEDS_GROSS", "PRICE_HIERARCHY_CHECK", score)

                p_gross_med = peer_gross_median.get((r["peer_group_key"], r["ms_drg"])) or overall_gross_median.get(r["ms_drg"])
                ccr = r["ccr"]
                markup = r["markup_over_cost"]
                if (
                    gross is not None
                    and p_gross_med is not None
                    and p_gross_med > 0
                    and float(gross) > cfg.gross_peer_multiple_threshold * p_gross_med
                ):
                    abnormal_ccr = (
                        (markup is not None and float(markup) >= 2.5)
                        or (ccr is not None and 0 < float(ccr) <= 0.25)
                        or (r["charge_to_allowed_ratio"] is not None and float(r["charge_to_allowed_ratio"]) >= 6.0)
                    )
                    if abnormal_ccr:
                        mult = float(gross) / p_gross_med
                        score = min(95.0, 55.0 + min(mult - 4.0, 6.0) * 6.0)
                        _register(
                            r,
                            "CHARGE_COST_DISCONNECT",
                            "CHARGE_TO_PEER_GROSS_AND_CCR",
                            score,
                            {"peer_median_gross_charge": round(p_gross_med, 2)},
                        )
            elif r["rate_category"] == "cash":
                comm_med = hosp_drg_comm_median.get((r["hospital_id"], r["ms_drg"]))
                if comm_med is not None and comm_med > 0 and rate > comm_med:
                    score = min(90.0, 55.0 + ((rate - comm_med) / comm_med) * 40.0)
                    _register(
                        r,
                        "CASH_EXCEEDS_COMMERCIAL_MEDIAN",
                        "PRICE_HIERARCHY_CHECK",
                        score,
                        {"hospital_commercial_median": round(comm_med, 2)},
                    )

        # ------------------------------------------------------------------
        # Detector 4: Contracted vs. 2026 Actual Allowed Divergence
        # ------------------------------------------------------------------
        for r in records:
            if r["rate_category"] != "commercial":
                continue
            claims = r["claim_count"]
            if claims is None or int(claims) < cfg.min_claim_count_for_paid_check:
                continue
            rate = float(r["normalized_case_rate"])
            med_allowed = r["median_allowed_amount"]
            p10 = r["allowed_p10"]
            p90 = r["allowed_p90"]

            diverges = (
                med_allowed is not None
                and float(med_allowed) > 0
                and abs(float(med_allowed) - rate) / rate > cfg.paid_divergence_pct_threshold
            )
            dispersed = (
                p10 is not None
                and p90 is not None
                and float(p10) > 0
                and (float(p90) / float(p10)) > cfg.paid_dispersion_p90_p10_ratio
            )
            if diverges:
                diff_pct = abs(float(med_allowed) - rate) / rate
                score = min(92.0, 55.0 + diff_pct * 45.0)
                _register(r, "PAID_CONTRACTED_DIVERGENCE", "CLAIMS_2026_DIVERGENCE", score)
            elif dispersed:
                ratio = float(p90) / float(p10)
                score = min(88.0, 50.0 + min(ratio - 3.0, 5.0) * 7.0)
                _register(r, "STOP_LOSS_DISPERSION", "CLAIMS_2026_DISPERSION", score)

        # ------------------------------------------------------------------
        # Detector 5: Multivariate ML Confirmation (IsolationForest)
        # ------------------------------------------------------------------
        ml_eligible = [
            r
            for r in records
            if r["rate_category"] == "commercial"
            and r["peer_group_size"] >= min_peers
            and cell_counts[(r["peer_group_key"], r["ms_drg"], "commercial")] >= min_peers
        ]
        if len(ml_eligible) >= 8:
            pct_mc_vals = [float(r["pct_of_medicare"]) for r in ml_eligible if r["pct_of_medicare"] is not None]
            med_pct_mc = float(np.median(pct_mc_vals)) if pct_mc_vals else 200.0
            markup_vals = [float(r["markup_over_cost"]) for r in ml_eligible if r["markup_over_cost"] is not None]
            med_markup = float(np.median(markup_vals)) if markup_vals else 1.5

            features: list[list[float]] = []
            for r in ml_eligible:
                pct_mc = float(r["pct_of_medicare"]) if r["pct_of_medicare"] is not None else med_pct_mc
                rz = float(r["peer_robust_z"]) if r["peer_robust_z"] is not None else 0.0
                h_med = hosp_drg_comm_median.get((r["hospital_id"], r["ms_drg"]), float(r["normalized_case_rate"]))
                payer_spread = float(r["normalized_case_rate"]) / h_med if h_med > 0 else 1.0
                mk = float(r["markup_over_cost"]) if r["markup_over_cost"] is not None else med_markup
                cm_code = CONVERSION_METHOD_CODE.get(str(r["conversion_method"] or ""), 3.0)
                features.append([pct_mc, rz, payer_spread, mk, cm_code])

            X = StandardScaler().fit_transform(np.asarray(features, dtype=float))
            iso = IsolationForest(
                contamination=iso_contam,
                random_state=cfg.isolation_forest_random_state,
            )
            preds = iso.fit_predict(X)
            raw_decision = -iso.decision_function(X)
            min_d, max_d = float(np.min(raw_decision)), float(np.max(raw_decision))
            span = max_d - min_d if max_d > min_d else 1.0
            ml_scores = [round(((float(v) - min_d) / span) * 100.0, 2) for v in raw_decision]

            # Map existing statistical/structural candidates by rate_id so ML boosts confidence
            existing_by_rate: dict[str, list[tuple[str, str]]] = defaultdict(list)
            for rid, atype in list(candidates):
                existing_by_rate[rid].append((rid, atype))

            for rec, pred, ml_sc in zip(ml_eligible, preds, ml_scores):
                if pred != -1:
                    continue
                rid = rec["rate_id"]
                if rid in existing_by_rate:
                    for key in existing_by_rate[rid]:
                        cand = candidates[key]
                        cand["ml_anomaly_score"] = ml_sc
                        cand["confidence_boosted"] = True
                        cand["severity_score"] = round(min(100.0, cand["severity_score"] + 15.0), 2)
                        cand["detection_method"] = f"{cand['detection_method']}+ISOLATION_FOREST"
                else:
                    _register(
                        rec,
                        "ML_MULTIVARIATE_OUTLIER",
                        "ISOLATION_FOREST",
                        max(45.0, min(85.0, ml_sc)),
                        {"ml_anomaly_score": ml_sc, "confidence_boosted": False},
                    )

        # Build explanations & insert into fact_anomalies
        conn.execute("DELETE FROM fact_anomalies")
        insert_rows: list[tuple[Any, ...]] = []

        for (rid, atype), ctx in sorted(candidates.items()):
            expl = build_anomaly_explanation(ctx)
            sev_score = float(ctx["severity_score"])
            sev_tier = _severity_tier_from_score(sev_score)
            exp_peer, exp_mc = _compute_exposure(
                float(ctx["normalized_case_rate"]),
                ctx.get("peer_median_rate"),
                ctx.get("medicare_expected_payment"),
                ctx.get("claim_count"),
            )
            insert_rows.append(
                (
                    f"ANOM_{rid}_{atype}",
                    ctx["benchmark_id"],
                    rid,
                    ctx["hospital_id"],
                    ctx["ms_drg"],
                    ctx["payer_name"],
                    ctx["rate_category"],
                    atype,
                    ctx["detection_method"],
                    sev_tier,
                    sev_score,
                    ctx.get("ml_anomaly_score"),
                    bool(ctx.get("confidence_boosted", False)),
                    exp_peer,
                    exp_mc,
                    expl.explanation_text,
                    expl.root_cause_hypothesis,
                    True,
                    LEAD_DISCLAIMER,
                )
            )
            if ctx.get("confidence_boosted"):
                summary.confidence_boosted_count += 1
            summary.by_anomaly_type[atype] = summary.by_anomaly_type.get(atype, 0) + 1
            summary.by_severity_tier[sev_tier] = summary.by_severity_tier.get(sev_tier, 0) + 1

        if insert_rows:
            bulk_insert_tuples(
                conn,
                "fact_anomalies",
                (
                    "anomaly_id", "benchmark_id", "rate_id", "hospital_id", "ms_drg", "payer_name",
                    "rate_category", "anomaly_type", "detection_method", "severity_tier",
                    "severity_score", "ml_anomaly_score", "confidence_boosted",
                    "exposure_vs_peer_median", "exposure_vs_medicare",
                    "explanation_text", "root_cause_hypothesis",
                    "is_lead_disclaimer", "lead_disclaimer_text",
                ),
                insert_rows,
            )

        summary.total_anomalies_flagged = len(insert_rows)
    finally:
        conn.close()

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Detect MS-DRG pricing anomalies in DuckDB.")
    parser.add_argument("--db-path", type=Path, default=None)
    parser.add_argument("--top-n", type=int, default=20)
    args = parser.parse_args()

    res = detect_anomalies(db_path=args.db_path, top_n_cohort_drgs=args.top_n)
    print(res.model_dump_json(indent=2))


if __name__ == "__main__":
    main()

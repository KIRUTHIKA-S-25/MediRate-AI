"""PS2 Dual-algorithm anomaly detection: IQR + Isolation Forest + Severity Inversions + Ghost/Mix-up/Inflation."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

from app.models.database import db_session, resolve_dataset_id, utc_now_iso
from app.services.benchmark_service import compute_and_store_benchmarks
from app.services.explanation_service import AUDIT_NOTICE, get_explanation_provider
from app.utils.config import (
    CHARGE_INFLATION_RATIO_THRESHOLD,
    IQR_MULTIPLIER,
    ISO_CONTAMINATION,
    ISO_RANDOM_STATE,
    MIN_COMPARABLE_RECORDS,
)


class AnomalyDetectionError(ValueError):
    """Raised when anomaly detection cannot run."""


def detect_anomalies(
    dataset_id: Optional[int] = None,
    iqr_multiplier: float = IQR_MULTIPLIER,
    contamination: Optional[float] = None,
    min_comparable_records: int = MIN_COMPARABLE_RECORDS,
    use_isolation_forest: bool = True,
    peer_adjust: bool = False,
) -> Dict[str, Any]:
    """
    Run IQR (primary) + Isolation Forest (supplementary) plus PS2 structural checks:
      - Severity inversions (more severe MCC/CC DRG priced below less severe tier)
      - Extreme charge-to-allowed inflation
      - Ghost/sentinel placeholder rates
      - APR-DRG vs MS-DRG mix-ups
    """
    if contamination is None:
        try:
            contamination = float(ISO_CONTAMINATION)
        except ValueError:
            contamination = 0.08

    bench_info = compute_and_store_benchmarks(
        dataset_id=dataset_id,
        iqr_multiplier=iqr_multiplier,
        min_comparable_records=min_comparable_records,
        peer_adjust=peer_adjust,
    )
    ds_id = bench_info["dataset_id"]
    group_stats = bench_info["groups"]
    key_col = "peer_group_key" if peer_adjust else "group_key"

    with db_session() as conn:
        ds_row = conn.execute("SELECT is_synthetic FROM datasets WHERE id = ?", (ds_id,)).fetchone()
        is_synthetic = bool(ds_row["is_synthetic"]) if ds_row else False

        rows = conn.execute(
            """
            SELECT id, hospital_name, hospital_anon_id, hospital_region, hospital_type,
                   teaching_status, procedure_code, code_type, drg_family, severity_level,
                   severity_rank, procedure_name, payer_name, billing_class, service_setting,
                   currency, service_date, negotiated_rate, raw_negotiated_value, methodology,
                   normalization_formula, gross_charge, discounted_cash_price,
                   median_allowed_amount, allowed_p10, allowed_p90, claim_count,
                   medicare_expected_rate, pct_of_medicare, charge_to_allowed_ratio,
                   is_ghost_rate, ghost_rate_reason, code_mixup_flag, group_key, peer_group_key
            FROM pricing_records
            WHERE dataset_id = ? AND is_valid = 1
            ORDER BY id ASC
            """,
            (ds_id,),
        ).fetchall()

    if not rows:
        raise AnomalyDetectionError("No valid pricing records available for anomaly detection.")

    df = pd.DataFrame([dict(r) for r in rows])
    df["negotiated_rate"] = df["negotiated_rate"].astype(float)
    df["active_key"] = df[key_col]

    # Attach group statistics only for non-ghost, non-mixup records
    df["group_size"] = df["active_key"].map(lambda k: group_stats.get(k, {}).get("record_count", 0))
    df["benchmark_median"] = df["active_key"].map(lambda k: group_stats.get(k, {}).get("median_rate"))
    df["q1_rate"] = df["active_key"].map(lambda k: group_stats.get(k, {}).get("q1_rate"))
    df["q3_rate"] = df["active_key"].map(lambda k: group_stats.get(k, {}).get("q3_rate"))
    df["iqr"] = df["active_key"].map(lambda k: group_stats.get(k, {}).get("iqr"))
    df["lower_bound"] = df["active_key"].map(lambda k: group_stats.get(k, {}).get("lower_bound"))
    df["upper_bound"] = df["active_key"].map(lambda k: group_stats.get(k, {}).get("upper_bound"))
    df["is_comparable"] = df.apply(
        lambda r: bool(group_stats.get(r["active_key"], {}).get("is_comparable", False))
        and not bool(r["is_ghost_rate"])
        and not bool(r["code_mixup_flag"]),
        axis=1,
    )

    df["price_ratio"] = np.where(
        df["benchmark_median"].notna() & (df["benchmark_median"].astype(float) > 0),
        df["negotiated_rate"] / df["benchmark_median"].astype(float),
        1.0,
    )
    df["deviation_pct"] = np.where(
        df["benchmark_median"].notna() & (df["benchmark_median"].astype(float) > 0),
        (df["price_ratio"] - 1.0) * 100.0,
        np.nan,
    )

    # --- Algorithm 1: IQR statistical test ---
    iqr_flags = np.zeros(len(df), dtype=int)
    iqr_dirs: List[Optional[str]] = [None] * len(df)
    for idx, row in df.iterrows():
        if not row["is_comparable"]:
            continue
        rate = float(row["negotiated_rate"])
        iqr_val = float(row["iqr"])
        lower = float(row["lower_bound"])
        upper = float(row["upper_bound"])
        median = float(row["benchmark_median"])
        if iqr_val == 0:
            if median > 0 and abs(rate - median) / median > 0.10:
                iqr_flags[idx] = 1
                iqr_dirs[idx] = "high_zero_iqr" if rate > median else "low_zero_iqr"
        else:
            if rate > upper:
                iqr_flags[idx] = 1
                iqr_dirs[idx] = "high"
            elif rate < lower:
                iqr_flags[idx] = 1
                iqr_dirs[idx] = "low"
    df["iqr_flag"] = iqr_flags
    df["iqr_direction"] = iqr_dirs

    # --- Algorithm 2: Isolation Forest (supplementary) ---
    iso_flags = np.zeros(len(df), dtype=int)
    iso_scores: List[Optional[float]] = [None] * len(df)
    comparable_mask = df["is_comparable"].values
    if use_isolation_forest and int(comparable_mask.sum()) >= max(min_comparable_records, 6):
        comp_df = df.loc[comparable_mask].copy()
        log_ratio = np.log(np.clip(comp_df["price_ratio"].astype(float).values, 1e-6, None))
        abs_dev = np.abs(comp_df["price_ratio"].astype(float).values - 1.0)
        log_rate = np.log1p(np.clip(comp_df["negotiated_rate"].astype(float).values, 0.0, None))
        features = np.column_stack([log_ratio, abs_dev, log_rate])
        features_scaled = StandardScaler().fit_transform(features)
        eff_contamination = min(max(float(contamination), 0.01), 0.4)
        model = IsolationForest(
            n_estimators=200,
            contamination=eff_contamination,
            random_state=ISO_RANDOM_STATE,
        )
        preds = model.fit_predict(features_scaled)
        scores = model.decision_function(features_scaled)
        for pos, orig_idx in enumerate(comp_df.index):
            iso_flags[orig_idx] = 1 if int(preds[pos]) == -1 else 0
            iso_scores[orig_idx] = round(float(scores[pos]), 4)
    df["iso_flag"] = iso_flags
    df["iso_score"] = iso_scores

    # --- PS2 Structural Check 1: Severity Inversion inside DRG families ---
    sev_inv_flags = np.zeros(len(df), dtype=int)
    sev_inv_notes: List[Optional[str]] = [None] * len(df)
    drg_clean = df[
        (df["code_type"] == "MS-DRG")
        & df["drg_family"].notna()
        & df["severity_rank"].notna()
        & (df["is_ghost_rate"] == 0)
        & (df["code_mixup_flag"] == 0)
    ]
    for _, grp in drg_clean.groupby(["hospital_name", "payer_name", "drg_family", "currency"]):
        if len(grp) < 2:
            continue
        items = grp.to_dict(orient="records")
        for idx_i, row_hi in zip(grp.index, items):
            hi_rank = int(row_hi["severity_rank"])
            hi_rate = float(row_hi["negotiated_rate"])
            for row_lo in items:
                lo_rank = int(row_lo["severity_rank"])
                lo_rate = float(row_lo["negotiated_rate"])
                if hi_rank > lo_rank and hi_rate < lo_rate:
                    sev_inv_flags[idx_i] = 1
                    sev_inv_notes[idx_i] = (
                        f"MS-DRG {row_hi['procedure_code']} ({row_hi['severity_level']}, ${hi_rate:,.2f}) "
                        f"is priced below less severe MS-DRG {row_lo['procedure_code']} ({row_lo['severity_level']}, ${lo_rate:,.2f})."
                    )
                    break
    df["severity_inversion_flag"] = sev_inv_flags
    df["severity_inversion_note"] = sev_inv_notes

    # --- PS2 Structural Check 2: Extreme Charge-to-Allowed Inflation ---
    charge_inf_flags = np.where(
        df["charge_to_allowed_ratio"].notna()
        & (df["charge_to_allowed_ratio"].astype(float) >= CHARGE_INFLATION_RATIO_THRESHOLD)
        & (df["is_ghost_rate"] == 0),
        1,
        0,
    )
    df["charge_inflation_flag"] = charge_inf_flags

    provider = get_explanation_provider()
    now = utc_now_iso()
    insert_rows: List[tuple] = []

    iqr_total = iso_total = both_total = anom_total = insuff_total = 0
    sev_inv_total = charge_inf_total = ghost_total = mixup_total = 0

    for _, row in df.iterrows():
        is_comp = bool(row["is_comparable"])
        iqr_f = bool(row["iqr_flag"])
        iso_f = bool(row["iso_flag"])
        sev_f = bool(row["severity_inversion_flag"])
        chg_f = bool(row["charge_inflation_flag"])
        ghost_f = bool(row["is_ghost_rate"])
        mixup_f = bool(row["code_mixup_flag"])
        score = None if pd.isna(row["iso_score"]) else float(row["iso_score"])
        med = None if pd.isna(row["benchmark_median"]) else float(row["benchmark_median"])
        dev = None if pd.isna(row["deviation_pct"]) else float(row["deviation_pct"])

        if ghost_f:
            comparability_status = "ghost_rate"
            combined_status = "Ghost / Sentinel Rate"
            algo = "Data Quality Rule"
            is_anom = 1
            ghost_total += 1
            anom_total += 1
        elif mixup_f:
            comparability_status = "code_mixup"
            combined_status = "Code Mix-up (APR-DRG)"
            algo = "Data Quality Rule"
            is_anom = 1
            mixup_total += 1
            anom_total += 1
        elif not is_comp and not sev_f and not chg_f:
            comparability_status = "insufficient_peers"
            combined_status = "Insufficient Peers"
            algo = "none"
            is_anom = 0
            insuff_total += 1
        elif iqr_f and iso_f:
            comparability_status = "comparable"
            combined_status = "Potential Anomaly (Both)"
            algo = "IQR + Isolation Forest"
            is_anom = 1
            iqr_total += 1
            iso_total += 1
            both_total += 1
            anom_total += 1
        elif iqr_f:
            comparability_status = "comparable"
            combined_status = "Potential Anomaly (IQR)"
            algo = "IQR"
            is_anom = 1
            iqr_total += 1
            anom_total += 1
        elif iso_f:
            comparability_status = "comparable"
            combined_status = "Potential Anomaly (Isolation Forest)"
            algo = "Isolation Forest"
            is_anom = 1
            iso_total += 1
            anom_total += 1
        elif sev_f:
            comparability_status = "comparable" if is_comp else "structural_only"
            combined_status = "Severity Inversion"
            algo = "DRG Severity Rule"
            is_anom = 1
            anom_total += 1
        elif chg_f:
            comparability_status = "comparable" if is_comp else "structural_only"
            combined_status = "Charge Inflation"
            algo = "Charge Ratio Rule"
            is_anom = 1
            anom_total += 1
        else:
            comparability_status = "comparable"
            combined_status = "Normal"
            algo = "IQR + Isolation Forest" if use_isolation_forest else "IQR"
            is_anom = 0

        if sev_f:
            sev_inv_total += 1
        if chg_f:
            charge_inf_total += 1

        # --- Financial Exposure ($ at Stake) & Priority Tiering ---
        rate_val = float(row["negotiated_rate"])
        raw_claims = None if pd.isna(row["claim_count"]) else int(row["claim_count"])
        claim_weighted = 1 if (raw_claims is not None and raw_claims > 0) else 0
        eff_claims = raw_claims if claim_weighted else 1
        med_exp_val = None if pd.isna(row["medicare_expected_rate"]) else float(row["medicare_expected_rate"])

        if ghost_f or mixup_f:
            exposure_med = 0.0
            exposure_mcr = 0.0
        else:
            exposure_med = round(max(0.0, rate_val - med) * eff_claims, 2) if med is not None else 0.0
            exposure_mcr = (
                round(max(0.0, rate_val - (1.5 * med_exp_val)) * eff_claims, 2)
                if med_exp_val is not None
                else 0.0
            )

        abs_dev = abs(dev) if dev is not None else 0.0
        if not is_anom:
            priority_tier = "Info"
            priority_score = 0.0
        elif ghost_f or mixup_f:
            priority_tier = "High"
            priority_score = 88.0
        elif (iqr_f and iso_f) or sev_f or (iqr_f and abs_dev >= 50.0):
            priority_tier = "High"
            priority_score = min(
                100.0,
                round(
                    70.0
                    + (12.0 if (iqr_f and iso_f) else 0.0)
                    + (12.0 if sev_f else 0.0)
                    + min(15.0, abs_dev / 10.0)
                    + (5.0 if exposure_med >= 100000 else 0.0),
                    1,
                ),
            )
        elif iqr_f or chg_f or (iso_f and abs_dev >= 25.0):
            priority_tier = "Medium"
            priority_score = min(
                69.9,
                round(
                    42.0
                    + (12.0 if iqr_f else 0.0)
                    + (10.0 if chg_f else 0.0)
                    + min(12.0, abs_dev / 8.0),
                    1,
                ),
            )
        else:
            priority_tier = "Low"
            priority_score = min(39.9, round(15.0 + min(20.0, abs_dev), 1))

        evidence = {
            "negotiated_rate": float(row["negotiated_rate"]),
            "currency": str(row["currency"]),
            "benchmark_median": med,
            "deviation_pct": dev,
            "q1_rate": None if pd.isna(row["q1_rate"]) else float(row["q1_rate"]),
            "q3_rate": None if pd.isna(row["q3_rate"]) else float(row["q3_rate"]),
            "iqr": None if pd.isna(row["iqr"]) else float(row["iqr"]),
            "lower_bound": None if pd.isna(row["lower_bound"]) else float(row["lower_bound"]),
            "upper_bound": None if pd.isna(row["upper_bound"]) else float(row["upper_bound"]),
            "iqr_flag": iqr_f,
            "iqr_direction": row["iqr_direction"],
            "iso_flag": iso_f,
            "iso_score": score,
            "severity_inversion_flag": sev_f,
            "severity_inversion_note": row["severity_inversion_note"],
            "charge_inflation_flag": chg_f,
            "charge_to_allowed_ratio": None if pd.isna(row["charge_to_allowed_ratio"]) else float(row["charge_to_allowed_ratio"]),
            "ghost_rate_flag": ghost_f,
            "ghost_rate_reason": row["ghost_rate_reason"],
            "code_mixup_flag": mixup_f,
            "methodology": row["methodology"],
            "normalization_formula": row["normalization_formula"],
            "medicare_expected_rate": None if pd.isna(row["medicare_expected_rate"]) else float(row["medicare_expected_rate"]),
            "pct_of_medicare": None if pd.isna(row["pct_of_medicare"]) else float(row["pct_of_medicare"]),
            "detection_algorithm": algo,
            "comparability_status": comparability_status,
            "group_size": int(row["group_size"]),
            "is_synthetic": is_synthetic,
        }
        explanation = provider.generate(evidence)
        explanation_text = f"{explanation['summary']} {explanation['why_flagged']}"

        insert_rows.append(
            (
                ds_id,
                int(row["id"]),
                str(row["active_key"]),
                str(row["hospital_name"]),
                str(row["procedure_code"]),
                str(row["procedure_name"]),
                str(row["payer_name"]),
                str(row["billing_class"]),
                str(row["service_setting"]),
                str(row["currency"]),
                row["service_date"],
                round(float(row["negotiated_rate"]), 2),
                round(med, 2) if med is not None else None,
                None if pd.isna(row["q1_rate"]) else round(float(row["q1_rate"]), 2),
                None if pd.isna(row["q3_rate"]) else round(float(row["q3_rate"]), 2),
                None if pd.isna(row["iqr"]) else round(float(row["iqr"]), 2),
                None if pd.isna(row["lower_bound"]) else round(float(row["lower_bound"]), 2),
                None if pd.isna(row["upper_bound"]) else round(float(row["upper_bound"]), 2),
                round(dev, 2) if dev is not None else None,
                1 if iqr_f else 0,
                row["iqr_direction"],
                1 if iso_f else 0,
                score,
                combined_status,
                is_anom,
                algo,
                comparability_status,
                int(row["group_size"]),
                json.dumps(explanation),
                explanation_text,
                now,
                row["hospital_anon_id"],
                row["hospital_region"],
                row["hospital_type"],
                row["teaching_status"],
                row["code_type"],
                row["drg_family"],
                row["severity_level"],
                row["methodology"],
                row["normalization_formula"],
                None if pd.isna(row["raw_negotiated_value"]) else float(row["raw_negotiated_value"]),
                None if pd.isna(row["gross_charge"]) else float(row["gross_charge"]),
                None if pd.isna(row["discounted_cash_price"]) else float(row["discounted_cash_price"]),
                None if pd.isna(row["median_allowed_amount"]) else float(row["median_allowed_amount"]),
                None if pd.isna(row["allowed_p10"]) else float(row["allowed_p10"]),
                None if pd.isna(row["allowed_p90"]) else float(row["allowed_p90"]),
                None if pd.isna(row["claim_count"]) else int(row["claim_count"]),
                None if pd.isna(row["medicare_expected_rate"]) else float(row["medicare_expected_rate"]),
                None if pd.isna(row["pct_of_medicare"]) else float(row["pct_of_medicare"]),
                None if pd.isna(row["charge_to_allowed_ratio"]) else float(row["charge_to_allowed_ratio"]),
                1 if sev_f else 0,
                row["severity_inversion_note"],
                1 if chg_f else 0,
                1 if ghost_f else 0,
                row["ghost_rate_reason"],
                1 if mixup_f else 0,
                explanation["root_cause_hypothesis"],
                exposure_med,
                exposure_mcr,
                claim_weighted,
                priority_tier,
                priority_score,
            )
        )

    total_exp_med = 0.0
    total_exp_mcr = 0.0
    high_c = med_c = low_c = 0
    for r_tup in insert_rows:
        # indices from end: -5 exposure_med, -4 exposure_mcr, -3 claim_weighted, -2 priority_tier, -1 priority_score
        total_exp_med += float(r_tup[-5])
        total_exp_mcr += float(r_tup[-4])
        pt = r_tup[-2]
        if pt == "High":
            high_c += 1
        elif pt == "Medium":
            med_c += 1
        elif pt == "Low":
            low_c += 1

    with db_session() as conn:
        # Preserve existing auditor dispositions across threshold re-runs
        prev_disp_rows = conn.execute(
            """
            SELECT pricing_record_id, disposition_status, reviewer_name, reviewer_notes, reviewed_at
            FROM anomaly_results
            WHERE dataset_id = ? AND (disposition_status != 'Unreviewed' OR reviewer_notes IS NOT NULL)
            """,
            (ds_id,),
        ).fetchall()
        prev_disp_map = {int(r["pricing_record_id"]): dict(r) for r in prev_disp_rows}

        conn.execute("DELETE FROM anomaly_results WHERE dataset_id = ?", (ds_id,))
        conn.executemany(
            """
            INSERT INTO anomaly_results (
                dataset_id, pricing_record_id, group_key, hospital_name,
                procedure_code, procedure_name, payer_name, billing_class,
                service_setting, currency, service_date, negotiated_rate,
                benchmark_median, q1_rate, q3_rate, iqr, lower_bound, upper_bound,
                deviation_pct, iqr_flag, iqr_direction, iso_flag, iso_score,
                combined_status, is_anomaly, detection_algorithm, comparability_status,
                group_size, explanation_json, explanation_text, created_at,
                hospital_anon_id, hospital_region, hospital_type, teaching_status,
                code_type, drg_family, severity_level, methodology, normalization_formula,
                raw_negotiated_value, gross_charge, discounted_cash_price,
                median_allowed_amount, allowed_p10, allowed_p90, claim_count,
                medicare_expected_rate, pct_of_medicare, charge_to_allowed_ratio,
                severity_inversion_flag, severity_inversion_note, charge_inflation_flag,
                ghost_rate_flag, ghost_rate_reason, code_mixup_flag, root_cause_hypothesis,
                exposure_vs_median, exposure_vs_medicare, exposure_is_claim_weighted,
                priority_tier, priority_score
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?
            )
            """,
            insert_rows,
        )
        if prev_disp_map:
            conn.executemany(
                """
                UPDATE anomaly_results
                SET disposition_status = ?, reviewer_name = ?, reviewer_notes = ?, reviewed_at = ?
                WHERE dataset_id = ? AND pricing_record_id = ?
                """,
                [
                    (
                        v["disposition_status"],
                        v["reviewer_name"],
                        v["reviewer_notes"],
                        v["reviewed_at"],
                        ds_id,
                        pr_id,
                    )
                    for pr_id, v in prev_disp_map.items()
                ],
            )
        conn.execute(
            "UPDATE datasets SET status = 'analyzed', anomalies_detected_at = ? WHERE id = ?",
            (now, ds_id),
        )

    total_eval = len(df)
    total_comp = int(comparable_mask.sum())
    stat_flagged = int(((df["iqr_flag"] == 1) | (df["iso_flag"] == 1)).sum())
    flagged_pct = round((anom_total / total_eval) * 100.0, 2) if total_eval > 0 else 0.0

    return {
        "dataset_id": ds_id,
        "total_evaluated": total_eval,
        "total_comparable": total_comp,
        "insufficient_peer_records": insuff_total,
        "iqr_flagged_count": iqr_total,
        "isolation_forest_flagged_count": iso_total,
        "both_flagged_count": both_total,
        "severity_inversion_count": sev_inv_total,
        "charge_inflation_count": charge_inf_total,
        "ghost_rate_count": ghost_total,
        "code_mixup_count": mixup_total,
        "total_potential_anomalies": anom_total,
        "statistical_anomaly_count": stat_flagged,
        "total_exposure_vs_median": round(total_exp_med, 2),
        "total_exposure_vs_medicare": round(total_exp_mcr, 2),
        "high_priority_count": high_c,
        "medium_priority_count": med_c,
        "low_priority_count": low_c,
        "flagged_percentage": flagged_pct,
        "iqr_multiplier": iqr_multiplier,
        "contamination": float(contamination),
        "min_comparable_records": min_comparable_records,
        "peer_adjust": peer_adjust,
        "notice": AUDIT_NOTICE,
        "message": (
            f"Evaluated {total_eval} records ({total_comp} comparable). "
            f"Flagged {anom_total} leads ({flagged_pct}%): {high_c} High, {med_c} Medium, {low_c} Low priority. "
            f"Est. exposure vs peer median: ${total_exp_med:,.0f}."
        ),
    }


def list_anomalies(
    dataset_id: Optional[int] = None,
    hospital_name: Optional[str] = None,
    procedure_code: Optional[str] = None,
    status: Optional[str] = None,
    algorithm: Optional[str] = None,
    priority: Optional[str] = None,
    disposition: Optional[str] = None,
    anomalies_only: bool = False,
    anonymize: bool = False,
) -> Dict[str, Any]:
    """Retrieve anomaly results with PS2 filters, exposure/priority, disposition, and anonymization."""
    with db_session() as conn:
        ds_id = resolve_dataset_id(conn, dataset_id)
        if ds_id is None:
            return {
                "dataset_id": None,
                "is_synthetic": False,
                "anonymized": anonymize,
                "summary": {
                    "total_records": 0,
                    "potential_anomalies": 0,
                    "both_count": 0,
                    "iqr_only_count": 0,
                    "iso_only_count": 0,
                    "severity_inversion_count": 0,
                    "charge_inflation_count": 0,
                    "ghost_rate_count": 0,
                    "code_mixup_count": 0,
                    "high_priority_count": 0,
                    "medium_priority_count": 0,
                    "low_priority_count": 0,
                    "confirmed_count": 0,
                    "false_positive_count": 0,
                    "under_review_count": 0,
                    "total_exposure_vs_median": 0.0,
                    "normal_count": 0,
                    "insufficient_peers_count": 0,
                },
                "filter_options": {"hospitals": [], "procedures": [], "statuses": []},
                "records": [],
                "notice": AUDIT_NOTICE,
            }

        ds_row = conn.execute("SELECT is_synthetic FROM datasets WHERE id = ?", (ds_id,)).fetchone()
        is_synthetic = bool(ds_row["is_synthetic"]) if ds_row else False

        all_rows = conn.execute(
            """
            SELECT hospital_name, hospital_anon_id, procedure_code, procedure_name,
                   combined_status, iqr_flag, iso_flag, is_anomaly,
                   severity_inversion_flag, charge_inflation_flag,
                   ghost_rate_flag, code_mixup_flag, priority_tier,
                   disposition_status, exposure_vs_median
            FROM anomaly_results WHERE dataset_id = ?
            """,
            (ds_id,),
        ).fetchall()

        both_c = sum(1 for r in all_rows if r["combined_status"] == "Potential Anomaly (Both)")
        iqr_only_c = sum(1 for r in all_rows if r["combined_status"] == "Potential Anomaly (IQR)")
        iso_only_c = sum(1 for r in all_rows if r["combined_status"] == "Potential Anomaly (Isolation Forest)")
        sev_c = sum(1 for r in all_rows if r["severity_inversion_flag"])
        chg_c = sum(1 for r in all_rows if r["charge_inflation_flag"])
        ghost_c = sum(1 for r in all_rows if r["ghost_rate_flag"])
        mixup_c = sum(1 for r in all_rows if r["code_mixup_flag"])
        high_c = sum(1 for r in all_rows if r["priority_tier"] == "High")
        med_c = sum(1 for r in all_rows if r["priority_tier"] == "Medium")
        low_c = sum(1 for r in all_rows if r["priority_tier"] == "Low")
        conf_c = sum(1 for r in all_rows if r["disposition_status"] == "Confirmed Lead")
        fp_c = sum(1 for r in all_rows if r["disposition_status"] == "False Positive")
        ur_c = sum(1 for r in all_rows if r["disposition_status"] == "Under Review")
        tot_exp = round(sum(float(r["exposure_vs_median"] or 0.0) for r in all_rows if r["is_anomaly"]), 2)
        normal_c = sum(1 for r in all_rows if r["combined_status"] == "Normal")
        insuff_c = sum(1 for r in all_rows if r["combined_status"] == "Insufficient Peers")
        total_anom = sum(1 for r in all_rows if r["is_anomaly"])

        procs = sorted(
            {(r["procedure_code"], r["procedure_name"]) for r in all_rows},
            key=lambda x: x[0],
        )
        filter_options = {
            "hospitals": sorted(
                {(r["hospital_anon_id"] if anonymize and r["hospital_anon_id"] else r["hospital_name"]) for r in all_rows}
            ),
            "procedures": [{"code": c, "name": n} for c, n in procs],
            "statuses": sorted({r["combined_status"] for r in all_rows}),
        }

        where = ["dataset_id = ?"]
        params: List[Any] = [ds_id]

        if hospital_name:
            where.append("(LOWER(hospital_name) = LOWER(?) OR LOWER(hospital_anon_id) = LOWER(?))")
            params.extend([hospital_name, hospital_name])
        if procedure_code:
            where.append("UPPER(procedure_code) = UPPER(?)")
            params.append(procedure_code)
        if anomalies_only:
            where.append("is_anomaly = 1")
        if priority:
            where.append("LOWER(priority_tier) = LOWER(?)")
            params.append(priority.strip())
        if disposition:
            where.append("LOWER(disposition_status) = LOWER(?)")
            params.append(disposition.strip())
        if status:
            st_lower = status.strip().lower()
            if st_lower in {"flagged", "potential anomaly", "anomaly"}:
                where.append("is_anomaly = 1")
            elif st_lower in {"both", "potential anomaly (both)"}:
                where.append("combined_status = 'Potential Anomaly (Both)'")
            elif st_lower in {"iqr", "iqr_only", "potential anomaly (iqr)"}:
                where.append("combined_status = 'Potential Anomaly (IQR)'")
            elif st_lower in {"isolation_forest", "iso_only", "potential anomaly (isolation forest)"}:
                where.append("combined_status = 'Potential Anomaly (Isolation Forest)'")
            elif st_lower in {"severity_inversion", "severity inversion"}:
                where.append("severity_inversion_flag = 1")
            elif st_lower in {"charge_inflation", "charge inflation"}:
                where.append("charge_inflation_flag = 1")
            elif st_lower in {"ghost", "ghost_rate", "ghost / sentinel rate"}:
                where.append("ghost_rate_flag = 1")
            elif st_lower in {"mixup", "code_mixup", "apr-drg"}:
                where.append("code_mixup_flag = 1")
            else:
                where.append("LOWER(combined_status) = LOWER(?)")
                params.append(status)
        if algorithm:
            alg = algorithm.strip().lower()
            if alg == "iqr":
                where.append("iqr_flag = 1")
            elif alg in {"iso", "isolation_forest", "isolation forest"}:
                where.append("iso_flag = 1")
            elif alg == "both":
                where.append("iqr_flag = 1 AND iso_flag = 1")

        sql = (
            "SELECT * FROM anomaly_results WHERE "
            + " AND ".join(where)
            + " ORDER BY is_anomaly DESC, priority_score DESC, exposure_vs_median DESC, "
              "ABS(COALESCE(deviation_pct, 0)) DESC"
        )
        rows = conn.execute(sql, params).fetchall()
        records = []
        for r in rows:
            d = dict(r)
            if anonymize and d.get("hospital_anon_id"):
                d["hospital_name"] = d["hospital_anon_id"]
            d["iqr_flag"] = bool(d["iqr_flag"])
            d["iso_flag"] = bool(d["iso_flag"])
            d["is_anomaly"] = bool(d["is_anomaly"])
            d["severity_inversion_flag"] = bool(d["severity_inversion_flag"])
            d["charge_inflation_flag"] = bool(d["charge_inflation_flag"])
            d["ghost_rate_flag"] = bool(d["ghost_rate_flag"])
            d["code_mixup_flag"] = bool(d["code_mixup_flag"])
            d["exposure_is_claim_weighted"] = bool(d.get("exposure_is_claim_weighted"))
            d["explanation"] = json.loads(d["explanation_json"])
            del d["explanation_json"]
            records.append(d)

    return {
        "dataset_id": ds_id,
        "is_synthetic": is_synthetic,
        "anonymized": anonymize,
        "summary": {
            "total_records": len(all_rows),
            "potential_anomalies": total_anom,
            "both_count": both_c,
            "iqr_only_count": iqr_only_c,
            "iso_only_count": iso_only_c,
            "severity_inversion_count": sev_c,
            "charge_inflation_count": chg_c,
            "ghost_rate_count": ghost_c,
            "code_mixup_count": mixup_c,
            "high_priority_count": high_c,
            "medium_priority_count": med_c,
            "low_priority_count": low_c,
            "confirmed_count": conf_c,
            "false_positive_count": fp_c,
            "under_review_count": ur_c,
            "total_exposure_vs_median": tot_exp,
            "normal_count": normal_c,
            "insufficient_peers_count": insuff_c,
        },
        "filter_options": filter_options,
        "records": records,
        "notice": AUDIT_NOTICE,
    }


def update_anomaly_disposition(
    anomaly_id: int,
    disposition_status: str,
    reviewer_name: Optional[str] = None,
    reviewer_notes: Optional[str] = None,
) -> Dict[str, Any]:
    """Update auditor disposition status & notes on an anomaly row and append audit log entry."""
    now = utc_now_iso()
    with db_session() as conn:
        existing = conn.execute(
            "SELECT id, dataset_id, disposition_status FROM anomaly_results WHERE id = ?",
            (anomaly_id,),
        ).fetchone()
        if not existing:
            raise AnomalyDetectionError(f"Anomaly record #{anomaly_id} not found.")

        prev_status = existing["disposition_status"]
        ds_id = int(existing["dataset_id"])

        conn.execute(
            """
            UPDATE anomaly_results
            SET disposition_status = ?, reviewer_name = ?, reviewer_notes = ?, reviewed_at = ?
            WHERE id = ?
            """,
            (
                disposition_status,
                (reviewer_name or "").strip() or None,
                (reviewer_notes or "").strip() or None,
                now,
                anomaly_id,
            ),
        )
        conn.execute(
            """
            INSERT INTO audit_disposition_log (
                anomaly_id, dataset_id, previous_status, new_status, reviewer_name, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                anomaly_id,
                ds_id,
                prev_status,
                disposition_status,
                (reviewer_name or "").strip() or "Auditor",
                (reviewer_notes or "").strip() or None,
                now,
            ),
        )
        history = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM audit_disposition_log WHERE anomaly_id = ? ORDER BY id DESC",
                (anomaly_id,),
            ).fetchall()
        ]

    return {
        "anomaly_id": anomaly_id,
        "previous_status": prev_status,
        "disposition_status": disposition_status,
        "reviewer_name": (reviewer_name or "").strip() or None,
        "reviewer_notes": (reviewer_notes or "").strip() or None,
        "reviewed_at": now,
        "history": history,
    }


def get_disposition_history(anomaly_id: int) -> List[Dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_disposition_log WHERE anomaly_id = ? ORDER BY id DESC",
            (anomaly_id,),
        ).fetchall()
    return [dict(r) for r in rows]

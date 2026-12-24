"""Audit report generation service producing downloadable PS2 CSV exports."""

from __future__ import annotations

import csv
import io
from typing import Any, List, Optional

from app.models.database import db_session, resolve_dataset_id


class ReportError(ValueError):
    """Raised when an audit report cannot be generated."""


def generate_audit_csv(
    dataset_id: Optional[int] = None,
    anomalies_only: bool = False,
    hospital_name: Optional[str] = None,
    procedure_code: Optional[str] = None,
    status: Optional[str] = None,
    priority: Optional[str] = None,
    disposition: Optional[str] = None,
    anonymize: bool = False,
) -> tuple[str, str]:
    """Generate downloadable PS2 CSV audit report with optional hospital anonymization."""
    with db_session() as conn:
        ds_id = resolve_dataset_id(conn, dataset_id)
        if ds_id is None:
            raise ReportError("No dataset found. Upload and analyze data before exporting a report.")

        ds_row = conn.execute(
            "SELECT filename, is_synthetic, anomalies_detected_at FROM datasets WHERE id = ?", (ds_id,)
        ).fetchone()
        if ds_row and not ds_row["anomalies_detected_at"]:
            raise ReportError(
                "Anomaly detection has not been run for this dataset yet. "
                "Please preprocess and run anomaly detection before exporting the CSV report."
            )

        where = ["dataset_id = ?"]
        params: List[Any] = [ds_id]

        if anomalies_only:
            where.append("is_anomaly = 1")
        if hospital_name:
            where.append("(LOWER(hospital_name) = LOWER(?) OR LOWER(hospital_anon_id) = LOWER(?))")
            params.extend([hospital_name, hospital_name])
        if procedure_code:
            where.append("UPPER(procedure_code) = UPPER(?)")
            params.append(procedure_code)
        if priority:
            where.append("LOWER(priority_tier) = LOWER(?)")
            params.append(priority.strip())
        if disposition:
            where.append("LOWER(disposition_status) = LOWER(?)")
            params.append(disposition.strip())
        if status:
            st = status.strip().lower()
            if st in {"flagged", "potential anomaly", "anomaly"}:
                where.append("is_anomaly = 1")
            elif st in {"severity_inversion", "severity inversion"}:
                where.append("severity_inversion_flag = 1")
            elif st in {"charge_inflation", "charge inflation"}:
                where.append("charge_inflation_flag = 1")
            elif st in {"ghost", "ghost_rate"}:
                where.append("ghost_rate_flag = 1")
            elif st in {"mixup", "code_mixup"}:
                where.append("code_mixup_flag = 1")
            else:
                where.append("LOWER(combined_status) = LOWER(?)")
                params.append(status)

        sql = (
            """
            SELECT hospital_name, hospital_anon_id, hospital_region, hospital_type, teaching_status,
                   procedure_code, code_type, drg_family, severity_level, procedure_name, payer_name,
                   billing_class, service_setting, currency, service_date,
                   methodology, raw_negotiated_value, negotiated_rate, normalization_formula,
                   gross_charge, discounted_cash_price, median_allowed_amount, allowed_p10, allowed_p90, claim_count,
                   medicare_expected_rate, pct_of_medicare, charge_to_allowed_ratio,
                   benchmark_median, q1_rate, q3_rate, iqr, lower_bound, upper_bound,
                   deviation_pct, group_size, comparability_status,
                   iqr_flag, iqr_direction, iso_flag, iso_score,
                   severity_inversion_flag, charge_inflation_flag, ghost_rate_flag, code_mixup_flag,
                   combined_status, detection_algorithm, root_cause_hypothesis, explanation_text,
                   exposure_vs_median, exposure_vs_medicare, priority_tier, priority_score,
                   disposition_status, reviewer_name, reviewer_notes, reviewed_at
            FROM anomaly_results
            WHERE """
            + " AND ".join(where)
            + " ORDER BY is_anomaly DESC, priority_score DESC, exposure_vs_median DESC, hospital_name ASC"
        )
        rows = conn.execute(sql, params).fetchall()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "hospital_name",
            "hospital_region",
            "hospital_type",
            "teaching_status",
            "code_type",
            "procedure_code",
            "drg_family",
            "severity_level",
            "procedure_name",
            "payer_name",
            "billing_class",
            "service_setting",
            "currency",
            "service_date",
            "methodology",
            "raw_negotiated_value",
            "normalized_case_rate",
            "normalization_formula",
            "gross_charge",
            "discounted_cash_price",
            "median_allowed_amount",
            "allowed_p10",
            "allowed_p90",
            "claim_count",
            "medicare_expected_rate",
            "pct_of_medicare",
            "charge_to_allowed_ratio",
            "benchmark_median",
            "q1",
            "q3",
            "iqr",
            "lower_bound",
            "upper_bound",
            "deviation_pct",
            "comparable_group_size",
            "comparability_status",
            "iqr_flag",
            "iqr_direction",
            "isolation_forest_flag",
            "isolation_forest_score",
            "severity_inversion_flag",
            "charge_inflation_flag",
            "ghost_rate_flag",
            "code_mixup_flag",
            "detection_result",
            "detection_algorithm",
            "priority_tier",
            "priority_score",
            "exposure_vs_median",
            "exposure_vs_medicare",
            "disposition_status",
            "reviewer_name",
            "reviewer_notes",
            "reviewed_at",
            "root_cause_hypothesis",
            "data_type",
            "audit_disclaimer",
            "explanation",
        ]
    )

    data_type = "SYNTHETIC_DEMO" if (ds_row and ds_row["is_synthetic"]) else "UPLOADED_DATA"
    disclaimer = "Potential anomaly for audit review only; not a determination of overpayment or fraud."

    for r in rows:
        h_display = (
            r["hospital_anon_id"]
            if (anonymize and r["hospital_anon_id"])
            else r["hospital_name"]
        )
        writer.writerow(
            [
                h_display,
                r["hospital_region"] or "",
                r["hospital_type"] or "",
                r["teaching_status"] or "",
                r["code_type"] or "",
                r["procedure_code"],
                r["drg_family"] or "",
                r["severity_level"] or "",
                r["procedure_name"],
                r["payer_name"],
                r["billing_class"],
                r["service_setting"],
                r["currency"],
                r["service_date"] or "",
                r["methodology"] or "",
                r["raw_negotiated_value"] if r["raw_negotiated_value"] is not None else "",
                r["negotiated_rate"],
                r["normalization_formula"] or "",
                r["gross_charge"] if r["gross_charge"] is not None else "",
                r["discounted_cash_price"] if r["discounted_cash_price"] is not None else "",
                r["median_allowed_amount"] if r["median_allowed_amount"] is not None else "",
                r["allowed_p10"] if r["allowed_p10"] is not None else "",
                r["allowed_p90"] if r["allowed_p90"] is not None else "",
                r["claim_count"] if r["claim_count"] is not None else "",
                r["medicare_expected_rate"] if r["medicare_expected_rate"] is not None else "",
                r["pct_of_medicare"] if r["pct_of_medicare"] is not None else "",
                r["charge_to_allowed_ratio"] if r["charge_to_allowed_ratio"] is not None else "",
                r["benchmark_median"] if r["benchmark_median"] is not None else "",
                r["q1_rate"] if r["q1_rate"] is not None else "",
                r["q3_rate"] if r["q3_rate"] is not None else "",
                r["iqr"] if r["iqr"] is not None else "",
                r["lower_bound"] if r["lower_bound"] is not None else "",
                r["upper_bound"] if r["upper_bound"] is not None else "",
                r["deviation_pct"] if r["deviation_pct"] is not None else "",
                r["group_size"],
                r["comparability_status"],
                "Yes" if r["iqr_flag"] else "No",
                r["iqr_direction"] or "",
                "Yes" if r["iso_flag"] else "No",
                r["iso_score"] if r["iso_score"] is not None else "",
                "Yes" if r["severity_inversion_flag"] else "No",
                "Yes" if r["charge_inflation_flag"] else "No",
                "Yes" if r["ghost_rate_flag"] else "No",
                "Yes" if r["code_mixup_flag"] else "No",
                r["combined_status"],
                r["detection_algorithm"],
                r["priority_tier"],
                r["priority_score"],
                r["exposure_vs_median"],
                r["exposure_vs_medicare"],
                r["disposition_status"],
                r["reviewer_name"] or "",
                r["reviewer_notes"] or "",
                r["reviewed_at"] or "",
                r["root_cause_hypothesis"] or "",
                data_type,
                disclaimer,
                r["explanation_text"],
            ]
        )

    suffix = "flagged_only" if anomalies_only else "full_audit"
    anon_tag = "_anonymized" if anonymize else ""
    filename = f"medirate_ai_ps2_audit_{ds_id}_{suffix}{anon_tag}.csv"
    return output.getvalue(), filename

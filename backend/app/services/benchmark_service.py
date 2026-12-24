"""Price benchmarking service with Medicare IPPS baseline & peer-adjusted grouping."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from app.models.database import db_session, resolve_dataset_id
from app.utils.config import IQR_MULTIPLIER, MIN_COMPARABLE_RECORDS


class BenchmarkError(ValueError):
    """Raised when benchmark computation cannot proceed."""


def compute_and_store_benchmarks(
    dataset_id: Optional[int] = None,
    iqr_multiplier: float = IQR_MULTIPLIER,
    min_comparable_records: int = MIN_COMPARABLE_RECORDS,
    peer_adjust: bool = False,
) -> Dict[str, Any]:
    """
    Compute comparable-group median, Q1, Q3, IQR, bounds, and Medicare % baseline.
    Excludes ghost rates and APR-DRG mix-ups so they never distort peer medians.
    """
    with db_session() as conn:
        ds_id = resolve_dataset_id(conn, dataset_id)
        if ds_id is None:
            raise BenchmarkError("No dataset found. Please upload and preprocess a dataset first.")

        rows = conn.execute(
            """
            SELECT id, hospital_name, procedure_code, code_type, procedure_name, payer_name,
                   negotiated_rate, billing_class, service_setting, currency,
                   group_key, peer_group_key, medicare_expected_rate, pct_of_medicare
            FROM pricing_records
            WHERE dataset_id = ? AND is_valid = 1 AND is_ghost_rate = 0 AND code_mixup_flag = 0
            """,
            (ds_id,),
        ).fetchall()

        if not rows:
            raise BenchmarkError("No valid non-ghost pricing records found for benchmarking.")

        df = pd.DataFrame([dict(r) for r in rows])
        key_col = "peer_group_key" if peer_adjust else "group_key"
        peer_mode = "peer_adjusted" if peer_adjust else "strict"

        benchmark_rows: List[tuple] = []
        group_stats: Dict[str, Dict[str, Any]] = {}

        for grp_key, grp in df.groupby(key_col, sort=True):
            proc_code = str(grp["procedure_code"].iloc[0])
            code_type = str(grp["code_type"].mode().iloc[0]) if not grp["code_type"].empty else "OTHER"
            payer = str(grp["payer_name"].iloc[0])
            billing_class = str(grp["billing_class"].mode().iloc[0]) if not grp["billing_class"].empty else "unspecified"
            setting = str(grp["service_setting"].mode().iloc[0]) if not grp["service_setting"].empty else "unspecified"
            currency = str(grp["currency"].iloc[0])
            proc_name = str(grp["procedure_name"].mode().iloc[0]) if not grp["procedure_name"].empty else proc_code

            rates = grp["negotiated_rate"].astype(float).values
            count = int(len(rates))

            median_val = float(np.median(rates))
            q1_val = float(np.percentile(rates, 25))
            q3_val = float(np.percentile(rates, 75))
            iqr_val = float(q3_val - q1_val)
            lower_val = float(q1_val - iqr_multiplier * iqr_val)
            upper_val = float(q3_val + iqr_multiplier * iqr_val)
            min_val = float(np.min(rates))
            max_val = float(np.max(rates))
            mean_val = float(np.mean(rates))
            is_comparable = 1 if count >= min_comparable_records else 0

            med_exp_vals = grp["medicare_expected_rate"].dropna().astype(float).values
            pct_med_vals = grp["pct_of_medicare"].dropna().astype(float).values
            med_exp_median = round(float(np.median(med_exp_vals)), 2) if len(med_exp_vals) > 0 else None
            pct_med_median = round(float(np.median(pct_med_vals)), 2) if len(pct_med_vals) > 0 else None

            benchmark_rows.append(
                (
                    ds_id,
                    grp_key,
                    proc_code,
                    proc_name,
                    payer,
                    billing_class,
                    setting,
                    currency,
                    count,
                    round(median_val, 2),
                    round(q1_val, 2),
                    round(q3_val, 2),
                    round(iqr_val, 2),
                    round(lower_val, 2),
                    round(upper_val, 2),
                    round(min_val, 2),
                    round(max_val, 2),
                    round(mean_val, 2),
                    is_comparable,
                    code_type,
                    med_exp_median,
                    pct_med_median,
                    peer_mode,
                )
            )
            group_stats[grp_key] = {
                "procedure_code": proc_code,
                "code_type": code_type,
                "procedure_name": proc_name,
                "payer_name": payer,
                "billing_class": billing_class,
                "service_setting": setting,
                "currency": currency,
                "record_count": count,
                "median_rate": round(median_val, 2),
                "q1_rate": round(q1_val, 2),
                "q3_rate": round(q3_val, 2),
                "iqr": round(iqr_val, 2),
                "lower_bound": round(lower_val, 2),
                "upper_bound": round(upper_val, 2),
                "min_rate": round(min_val, 2),
                "max_rate": round(max_val, 2),
                "mean_rate": round(mean_val, 2),
                "medicare_expected_median": med_exp_median,
                "median_pct_of_medicare": pct_med_median,
                "is_comparable": bool(is_comparable),
                "peer_mode": peer_mode,
            }

        conn.execute("DELETE FROM benchmarks WHERE dataset_id = ? AND peer_mode = ?", (ds_id, peer_mode))
        conn.executemany(
            """
            INSERT INTO benchmarks (
                dataset_id, group_key, procedure_code, procedure_name, payer_name,
                billing_class, service_setting, currency, record_count,
                median_rate, q1_rate, q3_rate, iqr, lower_bound, upper_bound,
                min_rate, max_rate, mean_rate, is_comparable, code_type,
                medicare_expected_median, median_pct_of_medicare, peer_mode
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            benchmark_rows,
        )

    return {
        "dataset_id": ds_id,
        "peer_mode": peer_mode,
        "group_count": len(group_stats),
        "comparable_group_count": sum(1 for g in group_stats.values() if g["is_comparable"]),
        "groups": group_stats,
    }


def get_benchmarks(
    dataset_id: Optional[int] = None,
    procedure_code: Optional[str] = None,
    payer_name: Optional[str] = None,
    billing_class: Optional[str] = None,
    service_setting: Optional[str] = None,
    currency: Optional[str] = None,
    hospital_name: Optional[str] = None,
    comparable_only: bool = False,
    peer_adjust: bool = False,
    anonymize: bool = False,
) -> Dict[str, Any]:
    """Return comparable-group benchmarks (strict or peer-adjusted) with Medicare baseline & 2026 paid fields."""
    peer_mode = "peer_adjusted" if peer_adjust else "strict"
    with db_session() as conn:
        ds_id = resolve_dataset_id(conn, dataset_id)
        if ds_id is None:
            return {
                "dataset_id": None,
                "is_synthetic": False,
                "peer_mode": peer_mode,
                "anonymized": anonymize,
                "filters": {},
                "filter_options": {
                    "procedures": [],
                    "payers": [],
                    "billing_classes": [],
                    "service_settings": [],
                    "currencies": [],
                    "hospitals": [],
                },
                "groups": [],
                "records": [],
                "notice": "No dataset uploaded yet.",
            }

        ds_row = conn.execute("SELECT is_synthetic FROM datasets WHERE id = ?", (ds_id,)).fetchone()
        is_synthetic = bool(ds_row["is_synthetic"]) if ds_row else False

        bench_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM benchmarks WHERE dataset_id = ? AND peer_mode = ?",
            (ds_id, peer_mode),
        ).fetchone()["cnt"]

    if bench_count == 0:
        try:
            compute_and_store_benchmarks(ds_id, peer_adjust=peer_adjust)
        except BenchmarkError:
            pass

    join_col = "peer_group_key" if peer_adjust else "group_key"
    with db_session() as conn:
        opt_rows = conn.execute(
            """
            SELECT DISTINCT procedure_code, procedure_name, payer_name, billing_class,
                            service_setting, currency, hospital_name, hospital_anon_id
            FROM pricing_records
            WHERE dataset_id = ? AND is_valid = 1 AND is_ghost_rate = 0 AND code_mixup_flag = 0
            """,
            (ds_id,),
        ).fetchall()

        procs = sorted(
            {(r["procedure_code"], r["procedure_name"]) for r in opt_rows if r["procedure_code"]},
            key=lambda x: x[0],
        )
        filter_options = {
            "procedures": [{"code": c, "name": n} for c, n in procs],
            "payers": sorted({r["payer_name"] for r in opt_rows if r["payer_name"]}),
            "billing_classes": sorted({r["billing_class"] for r in opt_rows if r["billing_class"]}),
            "service_settings": sorted({r["service_setting"] for r in opt_rows if r["service_setting"]}),
            "currencies": sorted({r["currency"] for r in opt_rows if r["currency"]}),
            "hospitals": sorted(
                {(r["hospital_anon_id"] if anonymize and r["hospital_anon_id"] else r["hospital_name"]) for r in opt_rows if r["hospital_name"]}
            ),
        }

        where_clauses = ["dataset_id = ?", "peer_mode = ?"]
        params: List[Any] = [ds_id, peer_mode]
        if procedure_code:
            where_clauses.append("UPPER(procedure_code) = UPPER(?)")
            params.append(procedure_code)
        if payer_name:
            where_clauses.append("LOWER(payer_name) = LOWER(?)")
            params.append(payer_name)
        if billing_class:
            where_clauses.append("LOWER(billing_class) = LOWER(?)")
            params.append(billing_class)
        if service_setting:
            where_clauses.append("LOWER(service_setting) = LOWER(?)")
            params.append(service_setting)
        if currency:
            where_clauses.append("UPPER(currency) = UPPER(?)")
            params.append(currency)
        if comparable_only:
            where_clauses.append("is_comparable = 1")

        sql_groups = (
            "SELECT * FROM benchmarks WHERE "
            + " AND ".join(where_clauses)
            + " ORDER BY procedure_code, payer_name, group_key"
        )
        group_rows = [dict(r) for r in conn.execute(sql_groups, params).fetchall()]
        for g in group_rows:
            g["is_comparable"] = bool(g["is_comparable"])

        rec_where = ["p.dataset_id = ?", "p.is_valid = 1", "p.is_ghost_rate = 0", "p.code_mixup_flag = 0", "b.peer_mode = ?"]
        rec_params: List[Any] = [ds_id, peer_mode]
        if procedure_code:
            rec_where.append("UPPER(p.procedure_code) = UPPER(?)")
            rec_params.append(procedure_code)
        if payer_name:
            rec_where.append("LOWER(p.payer_name) = LOWER(?)")
            rec_params.append(payer_name)
        if billing_class:
            rec_where.append("LOWER(p.billing_class) = LOWER(?)")
            rec_params.append(billing_class)
        if service_setting:
            rec_where.append("LOWER(p.service_setting) = LOWER(?)")
            rec_params.append(service_setting)
        if currency:
            rec_where.append("UPPER(p.currency) = UPPER(?)")
            rec_params.append(currency)
        if hospital_name:
            rec_where.append("(LOWER(p.hospital_name) = LOWER(?) OR LOWER(p.hospital_anon_id) = LOWER(?))")
            rec_params.extend([hospital_name, hospital_name])
        if comparable_only:
            rec_where.append("b.is_comparable = 1")

        sql_recs = (
            f"""
            SELECT p.id AS pricing_record_id, p.hospital_name, p.hospital_anon_id,
                   p.hospital_state, p.hospital_region, p.hospital_type, p.teaching_status,
                   p.wage_index, p.cost_to_charge_ratio,
                   p.procedure_code, p.code_type, p.drg_family, p.severity_level, p.procedure_name,
                   p.payer_name, p.negotiated_rate, p.raw_negotiated_value,
                   p.methodology, p.normalization_formula, p.gross_charge, p.discounted_cash_price,
                   p.median_allowed_amount, p.allowed_p10, p.allowed_p90, p.claim_count,
                   p.medicare_expected_rate, p.pct_of_medicare, p.charge_to_allowed_ratio,
                   p.billing_class, p.service_setting, p.currency, p.service_date, p.{join_col} AS group_key,
                   b.median_rate, b.q1_rate, b.q3_rate, b.iqr, b.lower_bound, b.upper_bound,
                   b.record_count AS group_size, b.is_comparable, b.medicare_expected_median,
                   b.median_pct_of_medicare,
                   a.combined_status, a.is_anomaly
            FROM pricing_records p
            JOIN benchmarks b
              ON p.dataset_id = b.dataset_id AND p.{join_col} = b.group_key
            LEFT JOIN anomaly_results a
              ON p.id = a.pricing_record_id
            WHERE """
            + " AND ".join(rec_where)
            + " ORDER BY p.procedure_code, p.payer_name, p.negotiated_rate DESC"
        )
        records = []
        for row in conn.execute(sql_recs, rec_params).fetchall():
            d = dict(row)
            if anonymize and d.get("hospital_anon_id"):
                d["hospital_name"] = d["hospital_anon_id"]
            median = d["median_rate"]
            rate = float(d["negotiated_rate"])
            d["deviation_pct"] = (
                round(((rate - median) / median) * 100.0, 2) if median and median > 0 else 0.0
            )
            d["is_comparable"] = bool(d["is_comparable"])
            d["is_anomaly"] = bool(d["is_anomaly"]) if d["is_anomaly"] is not None else False
            d["combined_status"] = d["combined_status"] or (
                "Insufficient Peers" if not d["is_comparable"] else "Not Evaluated"
            )
            records.append(d)

    return {
        "dataset_id": ds_id,
        "is_synthetic": is_synthetic,
        "peer_mode": peer_mode,
        "anonymized": anonymize,
        "filters": {
            "procedure_code": procedure_code,
            "payer_name": payer_name,
            "billing_class": billing_class,
            "service_setting": service_setting,
            "currency": currency,
            "hospital_name": hospital_name,
            "comparable_only": comparable_only,
            "peer_adjust": peer_adjust,
        },
        "filter_options": filter_options,
        "groups": group_rows,
        "records": records,
        "notice": (
            "Synthetic demonstration data — not actual hospital charges. "
            "Medicare expected rates are approximate IPPS estimates (weight × wage-adjusted base rate)."
            if is_synthetic
            else "Comparisons group strictly by matching code, payer, billing class, setting, and currency (or region + teaching status in Peer-Adjusted mode)."
        ),
    }


def get_top_drg_summary(dataset_id: Optional[int] = None, anonymize: bool = False) -> Dict[str, Any]:
    """Return top MS-DRG summary table combining peer rates, % of Medicare, and anomaly signals."""
    with db_session() as conn:
        ds_id = resolve_dataset_id(conn, dataset_id)
        if ds_id is None:
            return {"dataset_id": None, "top_drgs": []}

        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT procedure_code, procedure_name, drg_family, severity_level, code_type,
                       negotiated_rate, medicare_expected_rate, pct_of_medicare,
                       charge_to_allowed_ratio, claim_count, is_anomaly,
                       severity_inversion_flag, charge_inflation_flag, ghost_rate_flag,
                       code_mixup_flag
                FROM anomaly_results
                WHERE dataset_id = ?
                """,
                (ds_id,),
            ).fetchall()
        ]

    if not rows:
        return {"dataset_id": ds_id, "top_drgs": []}

    df = pd.DataFrame(rows)
    clean_df = df[(df["ghost_rate_flag"] == 0) & (df["code_mixup_flag"] == 0)]
    items: List[Dict[str, Any]] = []
    for code, grp in clean_df.groupby("procedure_code", sort=True):
        rates = grp["negotiated_rate"].astype(float).values
        med_pcts = grp["pct_of_medicare"].dropna().astype(float).values
        med_exps = grp["medicare_expected_rate"].dropna().astype(float).values
        ch_ratios = grp["charge_to_allowed_ratio"].dropna().astype(float).values
        claims = grp["claim_count"].dropna().astype(int).sum() if "claim_count" in grp else 0

        items.append(
            {
                "procedure_code": str(code),
                "procedure_name": str(grp["procedure_name"].mode().iloc[0]),
                "drg_family": grp["drg_family"].dropna().iloc[0] if not grp["drg_family"].dropna().empty else None,
                "severity_level": grp["severity_level"].dropna().iloc[0] if not grp["severity_level"].dropna().empty else None,
                "code_type": str(grp["code_type"].mode().iloc[0]),
                "record_count": int(len(grp)),
                "total_claims": int(claims),
                "median_rate": round(float(np.median(rates)), 2),
                "min_rate": round(float(np.min(rates)), 2),
                "max_rate": round(float(np.max(rates)), 2),
                "medicare_expected_median": round(float(np.median(med_exps)), 2) if len(med_exps) > 0 else None,
                "median_pct_of_medicare": round(float(np.median(med_pcts)), 1) if len(med_pcts) > 0 else None,
                "median_charge_ratio": round(float(np.median(ch_ratios)), 2) if len(ch_ratios) > 0 else None,
                "anomaly_count": int(grp["is_anomaly"].sum()),
                "severity_inversion_count": int(grp["severity_inversion_flag"].sum()),
                "charge_inflation_count": int(grp["charge_inflation_flag"].sum()),
            }
        )

    items.sort(key=lambda x: (-x["anomaly_count"], -(x["median_pct_of_medicare"] or 0), x["procedure_code"]))
    return {"dataset_id": ds_id, "anonymized": anonymize, "top_drgs": items}

"""Dashboard analytics aggregation service including PS2 top-DRG & % of Medicare views."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np

from app.models.database import db_session, parse_json_field, resolve_dataset_id
from app.services.benchmark_service import get_top_drg_summary


def get_dashboard_metrics(
    dataset_id: Optional[int] = None,
    procedure_code: Optional[str] = None,
    anonymize: bool = False,
) -> Dict[str, Any]:
    """Dynamically calculate KPIs, top-DRG stats, charts, and recent anomaly leads from SQLite."""
    with db_session() as conn:
        ds_id = resolve_dataset_id(conn, dataset_id)
        if ds_id is None:
            return {
                "has_data": False,
                "dataset": None,
                "anonymized": anonymize,
                "kpis": {
                    "total_records_analysed": 0,
                    "raw_records_uploaded": 0,
                    "hospital_count": 0,
                    "procedure_count": 0,
                    "payer_count": 0,
                    "potential_anomalies": 0,
                    "flagged_percentage": 0.0,
                    "comparable_groups": 0,
                    "duplicate_count": 0,
                    "excluded_count": 0,
                    "ghost_rate_count": 0,
                    "code_mixup_count": 0,
                    "methodology_converted_count": 0,
                    "severity_inversion_count": 0,
                    "charge_inflation_count": 0,
                    "median_pct_of_medicare": None,
                },
                "available_procedures": [],
                "selected_procedure": None,
                "hospital_price_comparison": [],
                "normal_vs_flagged": [],
                "algorithm_breakdown": [],
                "price_distribution": [],
                "top_drgs": [],
                "medicare_pct_by_drg": [],
                "recent_anomalies": [],
                "notice": "No dataset loaded yet. Upload a CSV/JSON MRF file or load a demo dataset.",
            }

        ds_row = conn.execute("SELECT * FROM datasets WHERE id = ?", (ds_id,)).fetchone()
        ds_info = {
            "id": int(ds_row["id"]),
            "filename": ds_row["filename"],
            "file_type": ds_row["file_type"],
            "schema_version": ds_row["schema_version"] or "generic",
            "data_source": ds_row["data_source"] if "data_source" in ds_row.keys() and ds_row["data_source"] else "uploaded_mrf",
            "status": ds_row["status"],
            "is_synthetic": bool(ds_row["is_synthetic"]),
            "uploaded_at": ds_row["uploaded_at"],
            "preprocessed_at": ds_row["preprocessed_at"],
            "anomalies_detected_at": ds_row["anomalies_detected_at"],
            "raw_row_count": int(ds_row["raw_row_count"]),
            "valid_row_count": int(ds_row["valid_row_count"]),
            "duplicate_count": int(ds_row["duplicate_count"]),
            "excluded_count": int(ds_row["excluded_count"]),
            "ghost_rate_count": int(ds_row["ghost_rate_count"] or 0),
            "code_mixup_count": int(ds_row["code_mixup_count"] or 0),
            "methodology_converted_count": int(ds_row["methodology_converted_count"] or 0),
            "quality_summary": parse_json_field(ds_row["quality_summary_json"], {}),
        }

        valid_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT hospital_name, hospital_anon_id, procedure_code, code_type, procedure_name,
                       payer_name, negotiated_rate, billing_class, service_setting, currency,
                       pct_of_medicare, medicare_expected_rate, is_ghost_rate, code_mixup_flag
                FROM pricing_records
                WHERE dataset_id = ? AND is_valid = 1
                """,
                (ds_id,),
            ).fetchall()
        ]

        anom_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, pricing_record_id, hospital_name, hospital_anon_id,
                       procedure_code, code_type, procedure_name, payer_name,
                       billing_class, service_setting, currency, negotiated_rate,
                       benchmark_median, deviation_pct, medicare_expected_rate, pct_of_medicare,
                       iqr_flag, iso_flag, iso_score, severity_inversion_flag,
                       charge_inflation_flag, ghost_rate_flag, code_mixup_flag,
                       combined_status, is_anomaly, detection_algorithm,
                       comparability_status, group_size, explanation_text, root_cause_hypothesis,
                       exposure_vs_median, exposure_vs_medicare, priority_tier, priority_score,
                       disposition_status, created_at
                FROM anomaly_results
                WHERE dataset_id = ?
                """,
                (ds_id,),
            ).fetchall()
        ]

        bench_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM benchmarks WHERE dataset_id = ? AND peer_mode = 'strict'", (ds_id,)
            ).fetchall()
        ]

    clean_valid = [r for r in valid_rows if not r["is_ghost_rate"] and not r["code_mixup_flag"]]
    hospitals = sorted({r["hospital_name"] for r in valid_rows if r["hospital_name"]})
    payers = sorted({r["payer_name"] for r in valid_rows if r["payer_name"]})
    proc_pairs = sorted(
        {(r["procedure_code"], r["procedure_name"], r["currency"]) for r in clean_valid if r["procedure_code"]},
        key=lambda x: x[0],
    )
    unique_procs = sorted({c for c, _, _ in proc_pairs})
    available_procedures = [
        {"code": c, "name": n, "currency": curr}
        for c, n, curr in sorted(
            {
                c: (c, n, curr)
                for c, n, curr in proc_pairs
                if curr == "USD" or c not in {pc for pc, _, pcurr in proc_pairs if pcurr == "USD"}
            }.values(),
            key=lambda x: x[0],
        )
    ]

    selected_proc = None
    if procedure_code and any(p["code"].upper() == procedure_code.upper() for p in available_procedures):
        selected_proc = next(p for p in available_procedures if p["code"].upper() == procedure_code.upper())
    elif available_procedures:
        preferred = next(
            (p for p in available_procedures if p["code"] in {"871", "470", "70553"}),
            available_procedures[0],
        )
        selected_proc = preferred

    potential_anomalies = sum(1 for r in anom_rows if r["is_anomaly"])
    both_count = sum(1 for r in anom_rows if r["combined_status"] == "Potential Anomaly (Both)")
    iqr_only_count = sum(1 for r in anom_rows if r["combined_status"] == "Potential Anomaly (IQR)")
    iso_only_count = sum(
        1 for r in anom_rows if r["combined_status"] == "Potential Anomaly (Isolation Forest)"
    )
    sev_count = sum(1 for r in anom_rows if r["severity_inversion_flag"])
    chg_count = sum(1 for r in anom_rows if r["charge_inflation_flag"])
    ghost_count = sum(1 for r in anom_rows if r["ghost_rate_flag"]) or ds_info["ghost_rate_count"]
    mixup_count = sum(1 for r in anom_rows if r["code_mixup_flag"]) or ds_info["code_mixup_count"]
    normal_count = sum(1 for r in anom_rows if r["combined_status"] == "Normal")
    insuff_count = sum(1 for r in anom_rows if r["combined_status"] == "Insufficient Peers")
    iqr_total = sum(1 for r in anom_rows if r["iqr_flag"])
    iso_total = sum(1 for r in anom_rows if r["iso_flag"])
    total_exp_med = round(sum(float(r["exposure_vs_median"] or 0.0) for r in anom_rows if r["is_anomaly"]), 2)
    total_exp_mcr = round(sum(float(r["exposure_vs_medicare"] or 0.0) for r in anom_rows if r["is_anomaly"]), 2)
    high_prio_count = sum(1 for r in anom_rows if r["priority_tier"] == "High")
    med_prio_count = sum(1 for r in anom_rows if r["priority_tier"] == "Medium")
    low_prio_count = sum(1 for r in anom_rows if r["priority_tier"] == "Low")
    confirmed_count = sum(1 for r in anom_rows if r["disposition_status"] == "Confirmed Lead")
    fp_count = sum(1 for r in anom_rows if r["disposition_status"] == "False Positive")

    total_eval = len(anom_rows) if anom_rows else len(valid_rows)
    flagged_pct = round((potential_anomalies / total_eval) * 100.0, 1) if total_eval > 0 and anom_rows else 0.0

    pct_med_vals = [float(r["pct_of_medicare"]) for r in clean_valid if r["pct_of_medicare"] is not None]
    median_pct_med = round(float(np.median(pct_med_vals)), 1) if pct_med_vals else None

    hospital_comparison: List[Dict[str, Any]] = []
    price_distribution: List[Dict[str, Any]] = []

    if selected_proc:
        sp_code = selected_proc["code"]
        sp_currency = selected_proc["currency"]
        sp_rows = [
            r for r in clean_valid if r["procedure_code"] == sp_code and r["currency"] == sp_currency
        ]
        cat_counts: Dict[tuple, int] = {}
        for r in sp_rows:
            key = (r["billing_class"], r["service_setting"])
            cat_counts[key] = cat_counts.get(key, 0) + 1
        dominant_cat = max(cat_counts, key=cat_counts.get) if cat_counts else None
        if dominant_cat:
            sp_rows = [r for r in sp_rows if (r["billing_class"], r["service_setting"]) == dominant_cat]
            selected_proc = {**selected_proc, "billing_class": dominant_cat[0], "service_setting": dominant_cat[1]}

        anom_lookup: Dict[str, bool] = {}
        for a in anom_rows:
            if a["procedure_code"] == sp_code and a["currency"] == sp_currency:
                if dominant_cat and (a["billing_class"], a["service_setting"]) != dominant_cat:
                    continue
                if a["is_anomaly"]:
                    anom_lookup[a["hospital_name"]] = True

        hosp_rates: Dict[str, List[float]] = {}
        hosp_anon: Dict[str, str] = {}
        for r in sp_rows:
            hosp_rates.setdefault(r["hospital_name"], []).append(float(r["negotiated_rate"]))
            if r.get("hospital_anon_id"):
                hosp_anon[r["hospital_name"]] = r["hospital_anon_id"]

        overall_median = float(np.median([float(r["negotiated_rate"]) for r in sp_rows])) if sp_rows else 0.0
        for h_name, rates in sorted(hosp_rates.items()):
            display_name = hosp_anon.get(h_name, h_name) if anonymize else h_name
            short = display_name.replace(" [DEMO]", "").replace(" Medical Center", "").replace(" Hospital", "")
            hospital_comparison.append(
                {
                    "hospital_name": display_name,
                    "short_name": short,
                    "median_rate": round(float(np.median(rates)), 2),
                    "min_rate": round(float(np.min(rates)), 2),
                    "max_rate": round(float(np.max(rates)), 2),
                    "peer_median": round(overall_median, 2),
                    "has_anomaly": bool(anom_lookup.get(h_name, False)),
                    "record_count": len(rates),
                }
            )

        rates_arr = np.array([float(r["negotiated_rate"]) for r in sp_rows])
        if len(rates_arr) > 0:
            bins = min(8, max(4, len(rates_arr) // 3))
            counts, edges = np.histogram(rates_arr, bins=bins)
            for i in range(len(counts)):
                lo, hi = float(edges[i]), float(edges[i + 1])
                price_distribution.append(
                    {
                        "range_label": f"{lo:,.0f}–{hi:,.0f}",
                        "min_val": round(lo, 2),
                        "max_val": round(hi, 2),
                        "count": int(counts[i]),
                    }
                )

    normal_vs_flagged = [
        {"name": "Normal", "value": normal_count, "color": "#0D9488"},
        {"name": "Potential Anomaly", "value": potential_anomalies, "color": "#E11D48"},
    ]
    if insuff_count > 0:
        normal_vs_flagged.append({"name": "Insufficient Peers", "value": insuff_count, "color": "#94A3B8"})

    algorithm_breakdown = [
        {"algorithm": "Both (IQR + IF)", "count": both_count},
        {"algorithm": "IQR Total", "count": iqr_total},
        {"algorithm": "Isolation Forest Total", "count": iso_total},
        {"algorithm": "Severity Inversions", "count": sev_count},
        {"algorithm": "Charge Inflation", "count": chg_count},
        {"algorithm": "Ghost / Mix-up", "count": ghost_count + mixup_count},
    ]

    top_drgs = get_top_drg_summary(ds_id, anonymize=anonymize).get("top_drgs", [])
    medicare_pct_by_drg = [
        {
            "code": f"DRG {d['procedure_code']}" if d["code_type"] == "MS-DRG" else d["procedure_code"],
            "procedure_name": d["procedure_name"],
            "median_pct_of_medicare": d["median_pct_of_medicare"],
            "anomaly_count": d["anomaly_count"],
        }
        for d in top_drgs
        if d["median_pct_of_medicare"] is not None
    ]

    recent_anomalies = sorted(
        [r for r in anom_rows if r["is_anomaly"]],
        key=lambda r: (
            -float(r["priority_score"] or 0.0),
            -float(r["exposure_vs_median"] or 0.0),
            -abs(float(r["deviation_pct"] or 0.0)),
        ),
    )[:10]
    for r in recent_anomalies:
        if anonymize and r.get("hospital_anon_id"):
            r["hospital_name"] = r["hospital_anon_id"]
        r["iqr_flag"] = bool(r["iqr_flag"])
        r["iso_flag"] = bool(r["iso_flag"])
        r["is_anomaly"] = bool(r["is_anomaly"])
        r["severity_inversion_flag"] = bool(r["severity_inversion_flag"])
        r["charge_inflation_flag"] = bool(r["charge_inflation_flag"])
        r["ghost_rate_flag"] = bool(r["ghost_rate_flag"])
        r["code_mixup_flag"] = bool(r["code_mixup_flag"])

    return {
        "has_data": True,
        "dataset": ds_info,
        "anonymized": anonymize,
        "kpis": {
            "total_records_analysed": len(valid_rows),
            "raw_records_uploaded": ds_info["raw_row_count"],
            "hospital_count": len(hospitals),
            "procedure_count": len(unique_procs),
            "payer_count": len(payers),
            "potential_anomalies": potential_anomalies,
            "flagged_percentage": flagged_pct,
            "comparable_groups": sum(1 for b in bench_rows if b["is_comparable"]),
            "duplicate_count": ds_info["duplicate_count"],
            "excluded_count": ds_info["excluded_count"],
            "ghost_rate_count": ghost_count,
            "code_mixup_count": mixup_count,
            "methodology_converted_count": ds_info["methodology_converted_count"],
            "severity_inversion_count": sev_count,
            "charge_inflation_count": chg_count,
            "median_pct_of_medicare": median_pct_med,
            "total_exposure_vs_median": total_exp_med,
            "total_exposure_vs_medicare": total_exp_mcr,
            "high_priority_count": high_prio_count,
            "medium_priority_count": med_prio_count,
            "low_priority_count": low_prio_count,
            "confirmed_count": confirmed_count,
            "false_positive_count": fp_count,
        },
        "available_procedures": available_procedures,
        "selected_procedure": selected_proc,
        "hospital_price_comparison": hospital_comparison,
        "normal_vs_flagged": normal_vs_flagged,
        "algorithm_breakdown": algorithm_breakdown,
        "price_distribution": price_distribution,
        "top_drgs": top_drgs,
        "medicare_pct_by_drg": medicare_pct_by_drg,
        "recent_anomalies": recent_anomalies,
        "notice": (
            "Synthetic demonstration data only — values do not represent actual hospital charges. "
            "Flagged items indicate leads for auditor review, not proven overpayments or fraud."
            if ds_info["is_synthetic"]
            else "Flagged items indicate statistical, ML, or structural pricing anomalies for review, not fraud."
        ),
    }

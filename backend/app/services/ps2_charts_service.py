"""PS2 storytelling chart series: DRG Severity Ladder & 2026 Paid-vs-Negotiated Gap."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np

from app.models.database import db_session, resolve_dataset_id


def get_ps2_chart_data(
    dataset_id: Optional[int] = None,
    drg_family: Optional[str] = None,
    procedure_code: Optional[str] = None,
    payer_name: Optional[str] = None,
    anonymize: bool = False,
) -> Dict[str, Any]:
    """
    Return two high-impact PS2 visualization datasets computed strictly from SQLite:
      1. severity_ladder: Side-by-side MCC / CC / no CC/MCC rates per hospital for a DRG family,
         surfacing inverted hospitals first.
      2. paid_vs_negotiated: Contracted $/case vs actual 2026 median allowed (with p10-p90 bounds).
    """
    with db_session() as conn:
        ds_id = resolve_dataset_id(conn, dataset_id)
        if ds_id is None:
            return {
                "dataset_id": None,
                "available_families": [],
                "selected_family": None,
                "severity_ladder": [],
                "available_codes": [],
                "selected_code": None,
                "paid_vs_negotiated": [],
            }

        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT hospital_name, hospital_anon_id, procedure_code, procedure_name,
                       drg_family, severity_level, payer_name, negotiated_rate,
                       median_allowed_amount, allowed_p10, allowed_p90, claim_count,
                       severity_inversion_flag, currency
                FROM anomaly_results
                WHERE dataset_id = ? AND ghost_rate_flag = 0 AND code_mixup_flag = 0
                """,
                (ds_id,),
            ).fetchall()
        ]

    if not rows:
        return {
            "dataset_id": ds_id,
            "available_families": [],
            "selected_family": None,
            "severity_ladder": [],
            "available_codes": [],
            "selected_code": None,
            "paid_vs_negotiated": [],
        }

    # --- 1. DRG Severity Ladder ---
    fam_rows = [r for r in rows if r.get("drg_family")]
    available_families = sorted({r["drg_family"] for r in fam_rows})
    selected_family = drg_family if drg_family in available_families else None
    if not selected_family and available_families:
        # Prefer a family with an actual inversion so the chart immediately tells a story
        inv_fams = [r["drg_family"] for r in fam_rows if r["severity_inversion_flag"]]
        selected_family = inv_fams[0] if inv_fams else available_families[0]

    severity_ladder: List[Dict[str, Any]] = []
    if selected_family:
        f_subset = [r for r in fam_rows if r["drg_family"] == selected_family]
        if payer_name:
            p_sub = [r for r in f_subset if r["payer_name"].lower() == payer_name.lower()]
            if p_sub:
                f_subset = p_sub

        # Group by hospital (pick median rate per severity level)
        hosp_map: Dict[str, Dict[str, Any]] = {}
        for r in f_subset:
            h_raw = r["hospital_name"]
            h_disp = r["hospital_anon_id"] if (anonymize and r.get("hospital_anon_id")) else h_raw
            short = h_disp.replace(" [DEMO]", "").replace(" MEDICAL CENTER", "").replace(" Medical Center", "").replace(" HOSPITAL", "").replace(" Hospital", "")[:22]
            entry = hosp_map.setdefault(
                h_raw,
                {
                    "hospital_name": h_disp,
                    "short_name": short,
                    "has_inversion": False,
                    "MCC_vals": [],
                    "CC_vals": [],
                    "NO_CC_vals": [],
                },
            )
            if r["severity_inversion_flag"]:
                entry["has_inversion"] = True
            sev = str(r.get("severity_level") or "")
            if sev == "MCC":
                entry["MCC_vals"].append(float(r["negotiated_rate"]))
            elif sev == "CC":
                entry["CC_vals"].append(float(r["negotiated_rate"]))
            else:
                entry["NO_CC_vals"].append(float(r["negotiated_rate"]))

        # Sort inverted hospitals FIRST, then highest spread
        candidates = []
        for entry in hosp_map.values():
            mcc = round(float(np.median(entry["MCC_vals"])), 2) if entry["MCC_vals"] else None
            cc = round(float(np.median(entry["CC_vals"])), 2) if entry["CC_vals"] else None
            nocc = round(float(np.median(entry["NO_CC_vals"])), 2) if entry["NO_CC_vals"] else None
            present = sum(1 for v in (mcc, cc, nocc) if v is not None)
            if present < 2:
                continue
            candidates.append(
                {
                    "hospital_name": entry["hospital_name"],
                    "short_name": entry["short_name"],
                    "has_inversion": entry["has_inversion"],
                    "MCC": mcc,
                    "CC": cc,
                    "no_CC_MCC": nocc,
                }
            )
        candidates.sort(key=lambda x: (-int(x["has_inversion"]), -(x["MCC"] or 0)))
        severity_ladder = candidates[:10]

    # --- 2. 2026 Paid-vs-Negotiated Gap Chart ---
    gap_rows = [
        r
        for r in rows
        if r.get("median_allowed_amount") is not None and float(r["median_allowed_amount"]) > 0
    ]
    available_codes = sorted(
        {(r["procedure_code"], r["procedure_name"]) for r in gap_rows},
        key=lambda x: x[0],
    )
    selected_code = procedure_code if any(c == procedure_code for c, _ in available_codes) else None
    if not selected_code and available_codes:
        preferred = next((c for c, _ in available_codes if c in {"871", "470", "291"}), available_codes[0][0])
        selected_code = preferred

    paid_vs_negotiated: List[Dict[str, Any]] = []
    if selected_code:
        c_subset = [r for r in gap_rows if r["procedure_code"] == selected_code]
        if payer_name:
            p_sub = [r for r in c_subset if r["payer_name"].lower() == payer_name.lower()]
            if p_sub:
                c_subset = p_sub

        for r in c_subset:
            h_disp = r["hospital_anon_id"] if (anonymize and r.get("hospital_anon_id")) else r["hospital_name"]
            short = h_disp.replace(" [DEMO]", "").replace(" MEDICAL CENTER", "").replace(" Medical Center", "").replace(" HOSPITAL", "").replace(" Hospital", "")[:22]
            neg = float(r["negotiated_rate"])
            paid = float(r["median_allowed_amount"])
            gap = round(neg - paid, 2)
            gap_pct = round(((neg - paid) / paid) * 100.0, 1) if paid > 0 else 0.0
            paid_vs_negotiated.append(
                {
                    "hospital_name": h_disp,
                    "short_name": short,
                    "payer_name": r["payer_name"],
                    "negotiated_rate": round(neg, 2),
                    "median_allowed": round(paid, 2),
                    "allowed_p10": round(float(r["allowed_p10"]), 2) if r.get("allowed_p10") else None,
                    "allowed_p90": round(float(r["allowed_p90"]), 2) if r.get("allowed_p90") else None,
                    "claim_count": int(r["claim_count"]) if r.get("claim_count") else None,
                    "gap_amount": gap,
                    "gap_pct": gap_pct,
                }
            )
        paid_vs_negotiated.sort(key=lambda x: -abs(x["gap_amount"]))
        paid_vs_negotiated = paid_vs_negotiated[:12]

    return {
        "dataset_id": ds_id,
        "available_families": available_families,
        "selected_family": selected_family,
        "severity_ladder": severity_ladder,
        "available_codes": [{"code": c, "name": n} for c, n in available_codes],
        "selected_code": selected_code,
        "paid_vs_negotiated": paid_vs_negotiated,
    }

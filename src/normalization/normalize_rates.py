"""Normalize validated MRF DRG payment methods onto a comparable $/case basis."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from config.settings import get_settings
from src.db.schema import bulk_insert_tuples, get_connection, initialize_database


class NormalizationSummary(BaseModel):
    """Telemetry returned after normalizing clean_mrf_drg into fact_drg_rates_normalized."""

    negotiated_rows_evaluated: int = 0
    normalized_rows_written: int = 0
    quarantined_unconvertible: int = 0
    by_conversion_method: dict[str, int] = Field(default_factory=dict)
    quarantined_by_reason: dict[str, int] = Field(default_factory=dict)


class NormalizedRateRecord(BaseModel):
    """Normalized $/case representation for one clean negotiated DRG row."""

    normalized_dollars_per_case: float
    conversion_method: str
    conversion_multiplier: float
    conversion_formula: str
    assumption_flag: str | None = None
    assumption_note: str
    sensitivity_low_dollars: float
    sensitivity_high_dollars: float
    resolved_gross_charge: float | None = None
    resolved_cash_price: float | None = None
    estimated_cost: float | None = None
    charge_to_allowed_ratio: float | None = None


def convert_clean_row_to_case_rate(
    row: dict[str, Any],
    *,
    gmlos: float | None = None,
    amlos: float | None = None,
    mrf_gross_charge: float | None = None,
    cms_avg_covered_charges: float | None = None,
    mrf_cash_price: float | None = None,
    hospital_ccr: float | None = None,
) -> tuple[NormalizedRateRecord | None, str | None]:
    """
    Convert one clean_mrf_drg negotiated row to comparable $/case.

    Returns (NormalizedRateRecord, None) on success, or (None, quarantine_reason)
    if the methodology cannot be reliably converted.
    """
    settings = get_settings()
    norm_cfg = settings.normalization

    rate_type = str(row.get("rate_type") or "").strip().lower()
    dollar = row.get("standard_charge_dollar")
    pct = row.get("standard_charge_percentage")
    est_allowed = row.get("estimated_amount")

    row_gross = row.get("gross_charge")
    base_mrf_gross = row_gross if (row_gross is not None and row_gross > 0) else (
        mrf_gross_charge if (mrf_gross_charge is not None and mrf_gross_charge > 0) else None
    )
    row_cash = row.get("discounted_cash_price")
    resolved_cash = row_cash if (row_cash is not None and row_cash > 0) else (
        mrf_cash_price if (mrf_cash_price is not None and mrf_cash_price > 0) else None
    )

    normalized_dollars: float
    conversion_method: str
    conversion_multiplier: float
    conversion_formula: str
    assumption_flag: str | None = None
    assumption_note: str
    sensitivity_low: float
    sensitivity_high: float
    resolved_gross: float | None = base_mrf_gross

    if rate_type == "negotiated_dollar":
        if dollar is None or dollar <= 0:
            return None, "UNCONVERTIBLE_METHOD"
        normalized_dollars = round(float(dollar), 2)
        conversion_method = "CASE_RATE"
        conversion_multiplier = 1.0
        conversion_formula = f"case_rate = ${normalized_dollars:,.2f}"
        assumption_note = f"Direct contracted case/DRG rate (${normalized_dollars:,.2f})."
        sensitivity_low = normalized_dollars
        sensitivity_high = normalized_dollars

    elif rate_type == "per_diem":
        if dollar is None or dollar <= 0:
            return None, "UNCONVERTIBLE_METHOD"
        used_gmlos = float(gmlos) if (gmlos is not None and gmlos > 0) else norm_cfg.default_gmlos_fallback
        assumed_los = not (gmlos is not None and gmlos > 0)
        low_los = min(2.0, used_gmlos)
        high_los = float(amlos) if (amlos is not None and amlos >= used_gmlos) else round(used_gmlos * 1.25, 2)

        normalized_dollars = round(float(dollar) * used_gmlos, 2)
        sensitivity_low = round(float(dollar) * low_los, 2)
        sensitivity_high = round(float(dollar) * high_los, 2)
        conversion_method = "PER_DIEM_X_GMLOS"
        conversion_multiplier = round(used_gmlos, 4)
        conversion_formula = f"${float(dollar):,.2f}/day * {used_gmlos:.2f} GMLOS days"
        assumption_flag = "ASSUMED_DEFAULT_GMLOS" if assumed_los else "CMS_IPPS_GMLOS"
        assumption_note = (
            f"Per-diem ${float(dollar):,.2f} multiplied by "
            f"{'fallback default' if assumed_los else 'CMS IPPS Table 5'} GMLOS ({used_gmlos:.2f}d); "
            f"sensitivity bounds use low={low_los:.2f}d and high AMLOS={high_los:.2f}d."
        )

    elif rate_type == "negotiated_pct":
        if pct is None or pct <= 0:
            return None, "UNCONVERTIBLE_METHOD"
        used_cms_fallback = False
        if base_mrf_gross is not None and base_mrf_gross > 0:
            gross_for_calc = float(base_mrf_gross)
        elif cms_avg_covered_charges is not None and cms_avg_covered_charges > 0:
            gross_for_calc = float(cms_avg_covered_charges)
            resolved_gross = gross_for_calc
            used_cms_fallback = True
        else:
            return None, "UNCONVERTIBLE_PCT_NO_GROSS"

        multiplier = float(pct) / 100.0
        normalized_dollars = round(multiplier * gross_for_calc, 2)
        conversion_method = "PCT_OF_CHARGES"
        conversion_multiplier = round(multiplier, 6)
        conversion_formula = f"{float(pct):.2f}% * ${gross_for_calc:,.2f}"
        sensitivity_low = round(normalized_dollars * norm_cfg.pct_charge_sensitivity_low_factor, 2)
        sensitivity_high = round(normalized_dollars * norm_cfg.pct_charge_sensitivity_high_factor, 2)
        assumption_flag = "FALLBACK_CMS_GROSS" if used_cms_fallback else "MRF_GROSS_CHARGE"
        gross_source_desc = (
            "CMS dim_medicare_provider_drg.avg_covered_charges fallback"
            if used_cms_fallback
            else "hospital MRF gross_charge"
        )
        assumption_note = (
            f"Contracted {float(pct):.2f}% of gross charges applied to {gross_source_desc} "
            f"(${gross_for_calc:,.2f})."
        )

    elif rate_type in {"algorithm", "other"}:
        if est_allowed is not None and est_allowed > 0:
            normalized_dollars = round(float(est_allowed), 2)
            conversion_method = "ESTIMATED_ALLOWED"
            conversion_multiplier = 1.0
            conversion_formula = f"estimated_allowed_amount = ${normalized_dollars:,.2f}"
            assumption_flag = "ESTIMATED_ALLOWED"
            assumption_note = (
                f"Algorithm/other methodology normalized using hospital-reported "
                f"estimated_allowed_amount (${normalized_dollars:,.2f})."
            )
            sensitivity_low = round(normalized_dollars * norm_cfg.pct_charge_sensitivity_low_factor, 2)
            sensitivity_high = round(normalized_dollars * norm_cfg.pct_charge_sensitivity_high_factor, 2)
        else:
            return None, "UNCONVERTIBLE_METHOD"
    else:
        return None, "UNCONVERTIBLE_METHOD"

    estimated_cost = (
        round(resolved_gross * float(hospital_ccr), 2)
        if (resolved_gross is not None and resolved_gross > 0 and hospital_ccr is not None and hospital_ccr > 0)
        else None
    )
    charge_ratio = (
        round(resolved_gross / normalized_dollars, 4)
        if (resolved_gross is not None and resolved_gross > 0 and normalized_dollars > 0)
        else None
    )

    return (
        NormalizedRateRecord(
            normalized_dollars_per_case=normalized_dollars,
            conversion_method=conversion_method,
            conversion_multiplier=conversion_multiplier,
            conversion_formula=conversion_formula,
            assumption_flag=assumption_flag,
            assumption_note=assumption_note,
            sensitivity_low_dollars=sensitivity_low,
            sensitivity_high_dollars=sensitivity_high,
            resolved_gross_charge=round(resolved_gross, 2) if resolved_gross is not None else None,
            resolved_cash_price=round(resolved_cash, 2) if resolved_cash is not None else None,
            estimated_cost=estimated_cost,
            charge_to_allowed_ratio=charge_ratio,
        ),
        None,
    )


def normalize_clean_rates(
    db_path: Path | str | None = None,
    *,
    source_file_name: str | None = None,
    batch_size: int = 5_000,
) -> NormalizationSummary:
    """Normalize valid negotiated DRG rows in clean_mrf_drg into fact_drg_rates_normalized."""
    initialize_database(db_path)
    conn = get_connection(db_path)
    summary = NormalizationSummary()

    try:
        drg_los_map = {
            row[0]: (row[1], row[2])
            for row in conn.execute("SELECT ms_drg, gmlos, amlos FROM dim_drg_reference").fetchall()
        }
        hosp_ccn_ccr = {
            row[0]: (row[1], row[2])
            for row in conn.execute("SELECT hospital_id, ccn, ccr FROM dim_hospitals").fetchall()
        }
        cms_gross_map = {
            (row[0], row[1]): row[2]
            for row in conn.execute(
                """
                SELECT provider_ccn, ms_drg, MAX(avg_covered_charges)
                FROM dim_medicare_provider_drg
                WHERE avg_covered_charges IS NOT NULL AND avg_covered_charges > 0
                GROUP BY provider_ccn, ms_drg
                """
            ).fetchall()
        }

        # Build MRF hospital+DRG gross and cash lookup maps from clean_mrf_drg
        mrf_gross_map: dict[tuple[str, str], float] = {}
        for hid, drg, gval in conn.execute(
            """
            SELECT
                COALESCE(hospital_id, hospital_ccn, 'UNKNOWN') AS hkey,
                ms_drg,
                MAX(
                    CASE
                        WHEN rate_type = 'gross' THEN standard_charge_dollar
                        ELSE gross_charge
                    END
                ) AS gval
            FROM clean_mrf_drg
            GROUP BY hkey, ms_drg
            """
        ).fetchall():
            if gval is not None and gval > 0:
                mrf_gross_map[(hid, drg)] = float(gval)

        mrf_cash_map: dict[tuple[str, str], float] = {}
        for hid, drg, cval in conn.execute(
            """
            SELECT
                COALESCE(hospital_id, hospital_ccn, 'UNKNOWN') AS hkey,
                ms_drg,
                MIN(
                    CASE
                        WHEN rate_type = 'cash' THEN standard_charge_dollar
                        ELSE discounted_cash_price
                    END
                ) AS cval
            FROM clean_mrf_drg
            WHERE (rate_type = 'cash' AND standard_charge_dollar > 0)
               OR (discounted_cash_price IS NOT NULL AND discounted_cash_price > 0)
            GROUP BY hkey, ms_drg
            """
        ).fetchall():
            if cval is not None and cval > 0:
                mrf_cash_map[(hid, drg)] = float(cval)

        read_cur = conn.cursor()
        # Clear prior normalized rows & normalization-stage quarantines idempotently
        if source_file_name:
            conn.execute(
                """
                DELETE FROM fact_drg_rates_normalized
                WHERE raw_id IN (
                    SELECT raw_id FROM clean_mrf_drg WHERE source_file_name = ?
                )
                """,
                [source_file_name],
            )
            conn.execute(
                """
                DELETE FROM mrf_quarantine
                WHERE source_file_name = ? AND quarantine_category = 'unconvertible_rate'
                """,
                [source_file_name],
            )
            cursor = read_cur.execute(
                """
                SELECT
                    clean_id, raw_id, hospital_id, hospital_ccn, source_file_name,
                    schema_version, ms_drg, code_type, description, payer_name,
                    plan_name, billing_class, setting, rate_type, methodology_raw,
                    standard_charge_dollar, standard_charge_percentage, gross_charge,
                    discounted_cash_price, estimated_amount, median_allowed_amount,
                    allowed_p10, allowed_p90, claim_count
                FROM clean_mrf_drg
                WHERE source_file_name = ?
                  AND rate_type NOT IN ('gross', 'cash')
                """,
                [source_file_name],
            )
        else:
            conn.execute("DELETE FROM fact_drg_rates_normalized")
            conn.execute("DELETE FROM mrf_quarantine WHERE quarantine_category = 'unconvertible_rate'")
            cursor = read_cur.execute(
                """
                SELECT
                    clean_id, raw_id, hospital_id, hospital_ccn, source_file_name,
                    schema_version, ms_drg, code_type, description, payer_name,
                    plan_name, billing_class, setting, rate_type, methodology_raw,
                    standard_charge_dollar, standard_charge_percentage, gross_charge,
                    discounted_cash_price, estimated_amount, median_allowed_amount,
                    allowed_p10, allowed_p90, claim_count
                FROM clean_mrf_drg
                WHERE rate_type NOT IN ('gross', 'cash')
                """
            )

        col_names = [d[0] for d in cursor.description]
        all_rows = cursor.fetchall()
        read_cur.close()
        insert_batch: list[tuple[Any, ...]] = []
        quarantine_batch: list[tuple[Any, ...]] = []

        def _flush() -> None:
            if insert_batch:
                bulk_insert_tuples(
                    conn,
                    "fact_drg_rates_normalized",
                    (
                        "rate_id", "raw_id", "hospital_id", "ms_drg", "payer_name", "plan_name",
                        "billing_class", "setting", "original_methodology",
                        "normalized_case_rate", "normalized_dollars_per_case",
                        "conversion_method", "conversion_multiplier", "conversion_formula",
                        "assumption_flag", "assumption_note",
                        "sensitivity_low_rate", "sensitivity_high_rate",
                        "gross_charge", "discounted_cash_price", "estimated_cost",
                        "median_allowed_amount", "allowed_p10", "allowed_p90", "claim_count",
                        "charge_to_allowed_ratio", "is_ghost_suspect", "is_excluded_from_median",
                    ),
                    [(*row_t, False, False) for row_t in insert_batch],
                )
                insert_batch.clear()
            if quarantine_batch:
                bulk_insert_tuples(
                    conn,
                    "mrf_quarantine",
                    (
                        "quarantine_id", "raw_id", "hospital_id", "source_file_name",
                        "schema_version", "code_raw", "quarantine_reason",
                        "quarantine_category", "raw_payload",
                    ),
                    quarantine_batch,
                    or_replace=True,
                )
                quarantine_batch.clear()

        for raw_tuple in all_rows:
            row = dict(zip(col_names, raw_tuple))
            summary.negotiated_rows_evaluated += 1

            hkey = row["hospital_id"] or row["hospital_ccn"] or "UNKNOWN"
            ms_drg = row["ms_drg"]
            gmlos, amlos = drg_los_map.get(ms_drg, (None, None))
            ccn_from_dim, ccr = hosp_ccn_ccr.get(row["hospital_id"], (None, None))
            ccn = row["hospital_ccn"] or ccn_from_dim

            converted, q_reason = convert_clean_row_to_case_rate(
                row,
                gmlos=gmlos,
                amlos=amlos,
                mrf_gross_charge=mrf_gross_map.get((hkey, ms_drg)),
                cms_avg_covered_charges=cms_gross_map.get((ccn, ms_drg)) if ccn else None,
                mrf_cash_price=mrf_cash_map.get((hkey, ms_drg)),
                hospital_ccr=ccr,
            )

            if converted is None:
                summary.quarantined_unconvertible += 1
                reason = q_reason or "UNCONVERTIBLE_METHOD"
                summary.quarantined_by_reason[reason] = summary.quarantined_by_reason.get(reason, 0) + 1
                quarantine_batch.append(
                    (
                        f"QNORM_{row['raw_id']}",
                        row["raw_id"],
                        row["hospital_id"],
                        row["source_file_name"],
                        row["schema_version"],
                        ms_drg,
                        reason,
                        "unconvertible_rate",
                        json.dumps(row, default=str),
                    )
                )
            else:
                summary.normalized_rows_written += 1
                cm = converted.conversion_method
                summary.by_conversion_method[cm] = summary.by_conversion_method.get(cm, 0) + 1
                insert_batch.append(
                    (
                        f"RATE_{row['raw_id']}",
                        row["raw_id"],
                        hkey,
                        ms_drg,
                        row["payer_name"] or "Unknown",
                        row["plan_name"],
                        row["billing_class"],
                        row["setting"],
                        row["methodology_raw"] or row["rate_type"],
                        converted.normalized_dollars_per_case,
                        converted.normalized_dollars_per_case,
                        converted.conversion_method,
                        converted.conversion_multiplier,
                        converted.conversion_formula,
                        converted.assumption_flag,
                        converted.assumption_note,
                        converted.sensitivity_low_dollars,
                        converted.sensitivity_high_dollars,
                        converted.resolved_gross_charge,
                        converted.resolved_cash_price,
                        converted.estimated_cost,
                        row["median_allowed_amount"],
                        row["allowed_p10"],
                        row["allowed_p90"],
                        row["claim_count"],
                        converted.charge_to_allowed_ratio,
                    )
                )

            if len(insert_batch) + len(quarantine_batch) >= max(batch_size, 25_000):
                _flush()

        _flush()
    finally:
        conn.close()

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Normalize clean_mrf_drg onto $/case basis.")
    parser.add_argument("--db-path", type=Path, default=None)
    parser.add_argument("--source-file", default=None)
    args = parser.parse_args()

    res = normalize_clean_rates(db_path=args.db_path, source_file_name=args.source_file)
    print(res.model_dump_json(indent=2))


if __name__ == "__main__":
    main()

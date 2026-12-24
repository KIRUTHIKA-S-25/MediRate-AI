"""Deterministic MRF data quality validator routing suspect rows to mrf_quarantine."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from config.settings import get_settings
from src.db.schema import bulk_insert_tuples, get_connection, initialize_database
from src.ingestion.common import normalize_rate_type, normalize_setting

REPEATING_NINE_VALUES = {
    99_999.0,
    99_999.99,
    999_999.0,
    999_999.99,
    9_999_999.0,
    9_999_999.99,
    99_999_999.0,
    999_999_999.0,
}

APR_CODE_SUFFIX_RE = re.compile(r"^(?:APR-?DRG[-\s:]*)?\d{3}-\d$", re.IGNORECASE)
FOUR_DIGIT_CODE_RE = re.compile(r"^(?:MS-?DRG|APR-?DRG|DRG)?[-\s:]*\d{4}$", re.IGNORECASE)
APR_DESC_RE = re.compile(
    r"\b(APR-?DRG|ALL PATIENT REFINED|SOI\s*[1-4]|ROM\s*[1-4]|SEVERITY\s+(?:LEVEL\s+)?[1-4])\b",
    re.IGNORECASE,
)
APR_WORDING_TIER_RE = re.compile(
    r"(?:-\s*|\bSOI\s*|\bSEVERITY\s+)(MINOR|MODERATE|MAJOR|EXTREME)\s*$",
    re.IGNORECASE,
)
MS_DRG_PREFIX_RE = re.compile(r"^(?:MS-?DRG|DRG)[-\s:]*(\d{1,3})$", re.IGNORECASE)

NEGOTIATED_RATE_TYPES = {"negotiated_dollar", "negotiated_pct", "per_diem", "algorithm"}


class QualityAuditSummary(BaseModel):
    """Summary counts returned after auditing raw_mrf_drg."""

    total_audited: int = 0
    clean_rows: int = 0
    quarantined_rows: int = 0
    quarantine_by_category: dict[str, int] = Field(default_factory=dict)
    quarantine_by_reason: dict[str, int] = Field(default_factory=dict)


class RowValidationResult(BaseModel):
    """Deterministic validation outcome for a single raw_mrf_drg row."""

    is_valid: bool
    ms_drg: str | None = None
    code_type: str = "MS-DRG"
    setting: str = "inpatient"
    rate_type: str = "other"
    quarantine_category: str | None = None
    quarantine_reason: str | None = None
    all_reasons: list[str] = Field(default_factory=list)


def _extract_rate_type(extra_attributes: Any, methodology_raw: Any, dollar: float | None, pct: float | None) -> str:
    if extra_attributes:
        try:
            attrs = json.loads(extra_attributes) if isinstance(extra_attributes, str) else dict(extra_attributes)
            rt = str(attrs.get("rate_type") or "").strip().lower()
            if rt:
                return rt
        except Exception:
            pass
    if methodology_raw:
        return normalize_rate_type(methodology_raw, has_dollar=dollar is not None, has_pct=pct is not None)
    return "other"


def _is_repeating_nines(val: float) -> bool:
    if val in REPEATING_NINE_VALUES:
        return True
    text = f"{val:.2f}".rstrip("0").rstrip(".")
    return bool(re.fullmatch(r"9{5,}(?:\.99)?", text))


def validate_raw_row(
    row: dict[str, Any],
    *,
    drg_reference: dict[str, str] | None = None,
    require_in_drg_reference: bool = False,
) -> RowValidationResult:
    """Evaluate all deterministic data-quality rules for one raw_mrf_drg row."""
    settings = get_settings()
    ghost_cfg = settings.ghost_thresholds
    ref_map = drg_reference or {}

    code_raw = str(row.get("code_raw") or "").strip()
    code_type_raw = str(row.get("code_type_raw") or "").strip()
    desc_raw = str(row.get("description_raw") or "").strip()
    payer_raw = str(row.get("payer_name_raw") or "").strip()
    setting_raw = str(row.get("setting_raw") or "").strip()
    dollar = row.get("standard_charge_dollar_raw")
    pct = row.get("standard_charge_percentage_raw")
    p10 = row.get("allowed_p10_raw")
    med = row.get("median_allowed_amount_raw")
    p90 = row.get("allowed_p90_raw")
    claim_count = row.get("claim_count_raw")

    rate_type = _extract_rate_type(
        row.get("extra_attributes"),
        row.get("methodology_raw"),
        dollar,
        pct,
    )
    setting_norm = normalize_setting(setting_raw)

    violations: list[tuple[str, str]] = []

    # 1. APR-DRG vs. MS-DRG mix-up & zero-padding checks
    is_apr = (
        "APR" in code_type_raw.upper()
        or bool(APR_CODE_SUFFIX_RE.match(code_raw))
        or bool(FOUR_DIGIT_CODE_RE.match(code_raw))
        or bool(APR_DESC_RE.search(desc_raw))
        or (
            bool(APR_WORDING_TIER_RE.search(desc_raw))
            and "CC" not in desc_raw.upper()
            and ("MS" in code_type_raw.upper() or "DRG" in code_type_raw.upper() or code_type_raw == "")
        )
    )
    ms_drg: str | None = None
    if is_apr:
        violations.append(("apr_drg_mixup", "APR_DRG_CONTAMINATION"))
    else:
        pref_match = MS_DRG_PREFIX_RE.match(code_raw)
        if pref_match:
            ms_drg = pref_match.group(1).zfill(3)
        elif code_raw.isdigit() and 1 <= len(code_raw) <= 3:
            ms_drg = code_raw.zfill(3)

        if ms_drg is None or ms_drg == "000":
            violations.append(("apr_drg_mixup", "INVALID_DRG_CODE_FORMAT"))
        elif ref_map and ms_drg not in ref_map and require_in_drg_reference:
            violations.append(("apr_drg_mixup", "UNKNOWN_MS_DRG_NOT_IN_REFERENCE"))

    # 2. Ghost / placeholder rate checks
    if dollar is not None:
        if dollar <= 0:
            violations.append(("ghost_rate", "GHOST_RATE_NON_POSITIVE"))
        elif dollar <= ghost_cfg.low_sentinel_max:
            violations.append(("ghost_rate", "GHOST_RATE_LOW_SENTINEL"))
        elif _is_repeating_nines(float(dollar)):
            violations.append(("ghost_rate", "GHOST_RATE_REPEATING_NINES"))
        elif dollar >= ghost_cfg.high_sentinel_min or dollar in {1_000_000.0, 10_000_000.0}:
            violations.append(("ghost_rate", "GHOST_RATE_HIGH_SENTINEL"))

    if pct is not None:
        if pct < 1.0 or pct > 200.0:
            violations.append(("ghost_rate", "GHOST_RATE_PCT_OUT_OF_RANGE"))

    # 3. Missing / ambiguous critical fields
    if setting_raw.lower() == "outpatient" or setting_norm == "outpatient":
        violations.append(("missing_fields", "NON_INPATIENT_SETTING_FOR_DRG"))
    if not rate_type or rate_type == "other":
        violations.append(("missing_fields", "MISSING_OR_AMBIGUOUS_RATE_TYPE"))
    if rate_type in NEGOTIATED_RATE_TYPES and not payer_raw:
        violations.append(("missing_fields", "MISSING_PAYER_NAME"))
    if dollar is None and pct is None:
        violations.append(("missing_fields", "MISSING_RATE_VALUES"))

    # 4. 2026 paid-data integrity checks
    if p10 is not None and med is not None and p10 > med:
        violations.append(("paid_data_integrity", "INVALID_QUANTILE_ORDER_P10_GT_MEDIAN"))
    if med is not None and p90 is not None and med > p90:
        violations.append(("paid_data_integrity", "INVALID_QUANTILE_ORDER_MEDIAN_GT_P90"))
    if p10 is not None and p90 is not None and p10 > p90:
        violations.append(("paid_data_integrity", "INVALID_QUANTILE_ORDER_P10_GT_P90"))
    has_allowed = p10 is not None or med is not None or p90 is not None
    if has_allowed and claim_count is not None and claim_count <= 0:
        violations.append(("paid_data_integrity", "INVALID_CLAIM_COUNT_NON_POSITIVE"))

    if violations:
        priority = {"apr_drg_mixup": 0, "ghost_rate": 1, "missing_fields": 2, "paid_data_integrity": 3}
        violations_sorted = sorted(violations, key=lambda item: priority.get(item[0], 99))
        primary_cat, primary_reason = violations_sorted[0]
        return RowValidationResult(
            is_valid=False,
            ms_drg=ms_drg,
            code_type="APR-DRG" if is_apr else (code_type_raw or "MS-DRG"),
            setting=setting_norm,
            rate_type=rate_type,
            quarantine_category=primary_cat,
            quarantine_reason=primary_reason,
            all_reasons=[r for _, r in violations_sorted],
        )

    return RowValidationResult(
        is_valid=True,
        ms_drg=ms_drg,
        code_type="MS-DRG",
        setting=setting_norm,
        rate_type=rate_type,
    )


def audit_raw_mrf_drg(
    db_path: Path | str | None = None,
    *,
    source_file_name: str | None = None,
    require_in_drg_reference: bool = False,
    batch_size: int = 5_000,
) -> QualityAuditSummary:
    """Audit every row in raw_mrf_drg, routing bad rows to mrf_quarantine and valid rows to clean_mrf_drg."""
    initialize_database(db_path)
    conn = get_connection(db_path)
    summary = QualityAuditSummary()

    try:
        drg_reference = {
            row[0]: row[1]
            for row in conn.execute("SELECT ms_drg, description FROM dim_drg_reference").fetchall()
        }

        read_cur = conn.cursor()
        if source_file_name:
            conn.execute("DELETE FROM clean_mrf_drg WHERE source_file_name = ?", [source_file_name])
            conn.execute("DELETE FROM mrf_quarantine WHERE source_file_name = ?", [source_file_name])
            cursor = read_cur.execute(
                """
                SELECT
                    raw_id, hospital_id, source_file_name, schema_version,
                    hospital_name_raw, provider_ccn_raw, code_type_raw, code_raw,
                    description_raw, payer_name_raw, plan_name_raw, billing_class_raw,
                    setting_raw, methodology_raw, standard_charge_dollar_raw,
                    standard_charge_percentage_raw, gross_charge_raw,
                    discounted_cash_price_raw, estimated_amount_raw,
                    median_allowed_amount_raw, allowed_p10_raw, allowed_p90_raw,
                    claim_count_raw, effective_date_raw, extra_attributes
                FROM raw_mrf_drg
                WHERE source_file_name = ?
                """,
                [source_file_name],
            )
        else:
            conn.execute("DELETE FROM clean_mrf_drg")
            conn.execute("DELETE FROM mrf_quarantine")
            cursor = read_cur.execute(
                """
                SELECT
                    raw_id, hospital_id, source_file_name, schema_version,
                    hospital_name_raw, provider_ccn_raw, code_type_raw, code_raw,
                    description_raw, payer_name_raw, plan_name_raw, billing_class_raw,
                    setting_raw, methodology_raw, standard_charge_dollar_raw,
                    standard_charge_percentage_raw, gross_charge_raw,
                    discounted_cash_price_raw, estimated_amount_raw,
                    median_allowed_amount_raw, allowed_p10_raw, allowed_p90_raw,
                    claim_count_raw, effective_date_raw, extra_attributes
                FROM raw_mrf_drg
                """
            )

        col_names = [desc[0] for desc in cursor.description]
        all_rows = cursor.fetchall()
        read_cur.close()
        clean_batch: list[tuple[Any, ...]] = []
        quarantine_batch: list[tuple[Any, ...]] = []

        def _flush() -> None:
            if clean_batch:
                bulk_insert_tuples(
                    conn,
                    "clean_mrf_drg",
                    (
                        "clean_id", "raw_id", "hospital_id", "hospital_ccn", "source_file_name",
                        "schema_version", "ms_drg", "code_type", "description", "payer_name",
                        "plan_name", "billing_class", "setting", "rate_type", "methodology_raw",
                        "standard_charge_dollar", "standard_charge_percentage", "gross_charge",
                        "discounted_cash_price", "estimated_amount", "median_allowed_amount",
                        "allowed_p10", "allowed_p90", "claim_count", "effective_date",
                    ),
                    clean_batch,
                )
                clean_batch.clear()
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
                )
                quarantine_batch.clear()

        for raw_tuple in all_rows:
            row = dict(zip(col_names, raw_tuple))
            summary.total_audited += 1
            result = validate_raw_row(
                row,
                drg_reference=drg_reference,
                require_in_drg_reference=require_in_drg_reference,
            )
            if result.is_valid:
                summary.clean_rows += 1
                clean_batch.append(
                    (
                        f"CLN_{row['raw_id']}",
                        row["raw_id"],
                        row["hospital_id"],
                        row["provider_ccn_raw"],
                        row["source_file_name"],
                        row["schema_version"],
                        result.ms_drg,
                        result.code_type,
                        row["description_raw"],
                        row["payer_name_raw"],
                        row["plan_name_raw"],
                        row["billing_class_raw"],
                        result.setting,
                        result.rate_type,
                        row["methodology_raw"],
                        row["standard_charge_dollar_raw"],
                        row["standard_charge_percentage_raw"],
                        row["gross_charge_raw"],
                        row["discounted_cash_price_raw"],
                        row["estimated_amount_raw"],
                        row["median_allowed_amount_raw"],
                        row["allowed_p10_raw"],
                        row["allowed_p90_raw"],
                        row["claim_count_raw"],
                        row["effective_date_raw"],
                    )
                )
            else:
                summary.quarantined_rows += 1
                cat = result.quarantine_category or "unknown"
                reason = result.quarantine_reason or "UNKNOWN"
                summary.quarantine_by_category[cat] = summary.quarantine_by_category.get(cat, 0) + 1
                summary.quarantine_by_reason[reason] = summary.quarantine_by_reason.get(reason, 0) + 1

                payload = dict(row)
                payload["all_reasons"] = result.all_reasons
                quarantine_batch.append(
                    (
                        f"Q_{row['raw_id']}",
                        row["raw_id"],
                        row["hospital_id"],
                        row["source_file_name"],
                        row["schema_version"],
                        row["code_raw"],
                        reason,
                        cat,
                        json.dumps(payload, default=str),
                    )
                )

            if len(clean_batch) + len(quarantine_batch) >= max(batch_size, 25_000):
                _flush()

        _flush()
    finally:
        conn.close()

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit raw_mrf_drg into clean_mrf_drg and mrf_quarantine.")
    parser.add_argument("--db-path", type=Path, default=None)
    parser.add_argument("--source-file", default=None)
    parser.add_argument("--strict-drg-ref", action="store_true")
    args = parser.parse_args()

    res = audit_raw_mrf_drg(
        db_path=args.db_path,
        source_file_name=args.source_file,
        require_in_drg_reference=args.strict_drg_ref,
    )
    print(res.model_dump_json(indent=2))


if __name__ == "__main__":
    main()

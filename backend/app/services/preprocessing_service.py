"""Data cleaning, normalization, PS2 $/case conversion, ghost-rate & code mix-up detection."""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from app.models.database import db_session, parse_json_field, resolve_dataset_id, utc_now_iso
from app.services.cms_reference_service import (
    _load_hospital_list,
    compute_medicare_expected_rate,
    get_actual_medicare_payment,
    get_drg_info,
    get_hospital_meta,
)
from app.services.ps2_normalization_service import (
    detect_code_type,
    detect_ghost_rate,
    normalize_methodology,
    normalize_to_case_rate,
)
from app.utils.column_mapper import infer_column_mapping

CURRENCY_SYMBOLS = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "₹": "INR",
}


class PreprocessingError(ValueError):
    """Raised when preprocessing cannot proceed."""


def _normalize_text(value: Any, mode: str = "title_keep") -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.lower() in {"", "nan", "none", "null", "n/a", "na", "-"}:
        return ""
    text = re.sub(r"\s+", " ", text)
    if mode == "upper":
        return text.upper()
    if mode == "lower_snake":
        return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return text


def _parse_optional_float(raw_val: Any) -> Optional[float]:
    if raw_val is None:
        return None
    if isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool):
        val = float(raw_val)
        return None if (math.isnan(val) or math.isinf(val) or val < 0) else round(val, 2)
    text = str(raw_val).strip()
    if text.lower() in {"", "nan", "none", "null", "n/a", "na"}:
        return None
    for sym in CURRENCY_SYMBOLS:
        text = text.replace(sym, "")
    cleaned = text.replace(",", "").replace(" ", "")
    cleaned = re.sub(r"^(USD|EUR|GBP|INR)", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"(USD|EUR|GBP|INR)$", "", cleaned, flags=re.IGNORECASE)
    try:
        val = float(cleaned)
    except ValueError:
        return None
    if math.isnan(val) or math.isinf(val) or val < 0:
        return None
    return round(val, 2)


def _parse_optional_int(raw_val: Any) -> Optional[int]:
    val = _parse_optional_float(raw_val)
    return int(round(val)) if val is not None else None


def _parse_rate_and_currency(raw_val: Any) -> Tuple[Optional[float], Optional[str], Optional[str]]:
    """
    Parse negotiated price into a numeric float (supports prefix & suffix ISO codes and currency symbols).
    Returns (rate, inferred_currency_code, error_reason).
    """
    if raw_val is None:
        return None, None, "missing_negotiated_rate"

    if isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool):
        num = float(raw_val)
        if math.isnan(num) or math.isinf(num):
            return None, None, "non_finite_negotiated_rate"
        if num <= 0:
            return None, None, "non_positive_negotiated_rate"
        return round(num, 4), None, None

    text = str(raw_val).strip()
    if text.lower() in {"", "nan", "none", "null", "n/a", "na"}:
        return None, None, "missing_negotiated_rate"

    inferred_curr = None
    for sym, code in CURRENCY_SYMBOLS.items():
        if sym in text:
            inferred_curr = code
            text = text.replace(sym, "")

    cleaned = text.replace(",", "").replace(" ", "")
    prefix_match = re.match(r"^(USD|EUR|GBP|INR)", cleaned, flags=re.IGNORECASE)
    if prefix_match:
        if not inferred_curr:
            inferred_curr = prefix_match.group(1).upper()
        cleaned = cleaned[prefix_match.end():]
    suffix_match = re.search(r"(USD|EUR|GBP|INR)$", cleaned, flags=re.IGNORECASE)
    if suffix_match:
        if not inferred_curr:
            inferred_curr = suffix_match.group(1).upper()
        cleaned = cleaned[:suffix_match.start()]

    try:
        num = float(cleaned)
    except ValueError:
        return None, inferred_curr, "invalid_numeric_negotiated_rate"

    if math.isnan(num) or math.isinf(num):
        return None, inferred_curr, "non_finite_negotiated_rate"
    if num <= 0:
        return None, inferred_curr, "non_positive_negotiated_rate"
    return round(num, 4), inferred_curr, None


def _build_group_key(
    procedure_code: str,
    payer_name: str,
    billing_class: str,
    service_setting: str,
    currency: str,
) -> str:
    return "|".join(
        [
            procedure_code.upper(),
            payer_name.lower(),
            billing_class.lower(),
            service_setting.lower(),
            currency.upper(),
        ]
    )


def _build_peer_group_key(
    procedure_code: str,
    payer_name: str,
    hospital_region: str,
    teaching_status: str,
    currency: str,
) -> str:
    t_bucket = "teaching" if ("teaching" in teaching_status.lower() and "non" not in teaching_status.lower()) else "non_teaching"
    return "|".join(
        [
            procedure_code.upper(),
            payer_name.lower(),
            hospital_region.lower() or "unknown",
            t_bucket,
            currency.upper(),
        ]
    )


def preprocess_dataset(
    dataset_id: Optional[int] = None,
    user_mapping: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """
    Normalize, validate, convert payment methods to $/case, detect ghost rates & APR-DRG mix-ups,
    attach CMS reference weights/metadata, and deduplicate exact records only.
    """
    with db_session() as conn:
        ds_id = resolve_dataset_id(conn, dataset_id)
        if ds_id is None:
            raise PreprocessingError("No dataset found. Please upload a CSV or JSON file first.")

        ds_row = conn.execute("SELECT * FROM datasets WHERE id = ?", (ds_id,)).fetchone()
        source_columns = parse_json_field(ds_row["source_columns_json"], [])
        stored_mapping = parse_json_field(ds_row["column_mapping_json"], {})
        mapping_input = user_mapping if user_mapping else stored_mapping
        mapping, missing_required, unmapped_columns = infer_column_mapping(source_columns, mapping_input)

        if missing_required:
            raise PreprocessingError(
                "Cannot preprocess dataset; missing required columns: " + ", ".join(missing_required)
            )

        raw_rows = conn.execute(
            "SELECT id, row_index, raw_json FROM raw_records WHERE dataset_id = ? ORDER BY row_index ASC",
            (ds_id,),
        ).fetchall()
        if not raw_rows:
            raise PreprocessingError("Dataset contains no raw records to preprocess.")

        def get_field(rec: Dict[str, Any], std_field: str) -> Any:
            src_col = mapping.get(std_field)
            return rec.get(src_col) if src_col else None

        missing_counts: Counter[str] = Counter()
        exclusion_counts: Counter[str] = Counter()
        currency_counts: Counter[str] = Counter()
        billing_class_counts: Counter[str] = Counter()
        service_setting_counts: Counter[str] = Counter()
        methodology_counts: Counter[str] = Counter()
        code_type_counts: Counter[str] = Counter()
        comparable_groups = set()
        warnings: List[str] = []

        seen_exact_keys = set()
        anon_counter: Dict[str, str] = {}
        cached_hospitals = _load_hospital_list()
        hospital_meta_cache: Dict[str, Dict[str, Any]] = {}
        actual_medicare_map: Dict[Tuple[str, str], float] = {
            (str(row["ccn"]).zfill(6), str(row["ms_drg"]).zfill(3)): float(row["avg_medicare_payments"])
            for row in conn.execute(
                "SELECT ccn, ms_drg, avg_medicare_payments FROM cms_medicare_inpatient WHERE avg_medicare_payments IS NOT NULL"
            ).fetchall()
        }
        drg_ref_map: Dict[str, Dict[str, Any]] = {
            str(row["ms_drg"]).zfill(3): {
                "ms_drg": str(row["ms_drg"]).zfill(3),
                "drg_family": row["drg_family"],
                "severity_level": row["severity_level"],
                "severity_rank": int(row["severity_rank"] or 1),
                "description": row["description"],
                "drg_weight": float(row["drg_weight"]),
                "gmlos": float(row["gmlos"]) if row["gmlos"] is not None else None,
            }
            for row in conn.execute("SELECT * FROM cms_drg_weights").fetchall()
        }
        processed_rows: List[Tuple[Any, ...]] = []

        valid_count = 0
        duplicate_count = 0
        excluded_count = 0
        ghost_count = 0
        mixup_count = 0
        converted_count = 0
        defaulted_billing_class = 0
        defaulted_setting = 0
        defaulted_currency = 0
        now = utc_now_iso()

        for r in raw_rows:
            raw_record_id = int(r["id"])
            rec = json.loads(r["raw_json"])

            hospital_name = _normalize_text(get_field(rec, "hospital_name"))
            procedure_code = _normalize_text(get_field(rec, "procedure_code"), mode="upper")
            procedure_name = _normalize_text(get_field(rec, "procedure_name"))
            payer_name = _normalize_text(get_field(rec, "payer_name"))
            billing_class_raw = _normalize_text(get_field(rec, "billing_class"), mode="lower_snake")
            setting_raw = _normalize_text(get_field(rec, "service_setting"), mode="lower_snake")
            currency_raw = _normalize_text(get_field(rec, "currency"), mode="upper")
            service_date = _normalize_text(get_field(rec, "service_date"))
            raw_code_type = get_field(rec, "code_type")
            raw_methodology = get_field(rec, "methodology")

            gross_charge = _parse_optional_float(get_field(rec, "gross_charge"))
            discounted_cash = _parse_optional_float(get_field(rec, "discounted_cash_price"))
            median_allowed = _parse_optional_float(get_field(rec, "median_allowed_amount"))
            allowed_p10 = _parse_optional_float(get_field(rec, "allowed_p10"))
            allowed_p90 = _parse_optional_float(get_field(rec, "allowed_p90"))
            claim_count = _parse_optional_int(get_field(rec, "claim_count"))

            raw_rate, inferred_curr, rate_err = _parse_rate_and_currency(
                get_field(rec, "negotiated_rate")
            )

            # Pad 3-digit MS-DRG codes consistently
            if procedure_code.isdigit() and len(procedure_code) <= 3:
                procedure_code = procedure_code.zfill(3)

            # Track raw missingness
            if not hospital_name:
                missing_counts["hospital_name"] += 1
            if not procedure_code:
                missing_counts["procedure_code"] += 1
            if not procedure_name:
                missing_counts["procedure_name"] += 1
            if not payer_name:
                missing_counts["payer_name"] += 1
            if rate_err == "missing_negotiated_rate":
                missing_counts["negotiated_rate"] += 1
            if not billing_class_raw:
                missing_counts["billing_class"] += 1
            if not setting_raw:
                missing_counts["service_setting"] += 1
            if not currency_raw:
                missing_counts["currency"] += 1
            if not service_date:
                missing_counts["service_date"] += 1

            billing_class = billing_class_raw or "unspecified"
            if not billing_class_raw:
                defaulted_billing_class += 1
            service_setting = setting_raw or "unspecified"
            if not setting_raw:
                defaulted_setting += 1
            currency = currency_raw or inferred_curr or "USD"
            if not currency_raw and not inferred_curr:
                defaulted_currency += 1

            # CMS Reference joins (in-memory dict lookups loaded once per batch)
            code_type, code_mixup_flag, mixup_note = detect_code_type(
                raw_code_type, procedure_code, procedure_name
            )
            drg_info = drg_ref_map.get(procedure_code.zfill(3)) if (code_type == "MS-DRG" and procedure_code.isdigit()) else None
            if not procedure_name and drg_info:
                procedure_name = drg_info["description"]
            elif not procedure_name and procedure_code:
                procedure_name = f"Procedure {procedure_code}"

            raw_ccn = rec.get("ccn") or rec.get("CCN") or rec.get("facility_id") or rec.get("Facility ID") or rec.get("Provider Id")
            raw_state = rec.get("state") or rec.get("State") or rec.get("Provider State")
            cache_key = (str(raw_ccn or ""), str(raw_state or ""), hospital_name)
            if hospital_name and cache_key not in hospital_meta_cache:
                meta_found = get_hospital_meta(
                    hospital_name,
                    fallback_index=len(anon_counter) + 1,
                    cached_hospitals=cached_hospitals,
                    ccn_hint=str(raw_ccn) if raw_ccn else None,
                    state_hint=str(raw_state) if raw_state else None,
                )
                hospital_meta_cache[cache_key] = meta_found
                anon_counter[hospital_name] = meta_found["anon_id"]
            h_meta = hospital_meta_cache.get(cache_key, {}) if hospital_name else {}
            h_anon_id = anon_counter.get(hospital_name) if hospital_name else None
            h_ccn = h_meta.get("ccn", "")
            h_state = h_meta.get("state")
            h_region = h_meta.get("region")
            h_type = h_meta.get("hospital_type")
            h_teaching = h_meta.get("teaching_status")
            wage_index = h_meta.get("wage_index") if h_meta else 1.0
            ccr = h_meta.get("cost_to_charge_ratio")

            drg_family = drg_info["drg_family"] if drg_info else None
            severity_level = drg_info["severity_level"] if drg_info else None
            severity_rank = drg_info["severity_rank"] if drg_info else None
            drg_weight = drg_info["drg_weight"] if drg_info else None
            gmlos = drg_info["gmlos"] if drg_info else None

            methodology = normalize_methodology(raw_methodology, procedure_code)

            reasons: List[str] = []
            if not hospital_name:
                reasons.append("missing_hospital_name")
            if not procedure_code:
                reasons.append("missing_procedure_code")
            if not payer_name:
                reasons.append("missing_payer_name")
            if rate_err:
                reasons.append(rate_err)

            normalized_rate: Optional[float] = None
            norm_formula = ""
            norm_assumed = 0
            is_ghost = 0
            ghost_reason: Optional[str] = None
            medicare_exp: Optional[float] = None
            pct_of_medicare: Optional[float] = None
            charge_ratio: Optional[float] = None
            is_valid = 1
            is_duplicate = 0
            exclusion_reason: Optional[str] = None
            group_key: Optional[str] = None
            peer_group_key: Optional[str] = None

            if not reasons:
                normalized_rate, norm_formula, norm_assumed_b, conv_err = normalize_to_case_rate(
                    raw_rate, methodology, gross_charge, gmlos
                )
                norm_assumed = 1 if norm_assumed_b else 0
                if conv_err:
                    reasons.append(conv_err)
                elif methodology in {"per_diem", "percent_of_charges"}:
                    converted_count += 1

            # Check ghost / sentinel rates on BOTH raw and normalized rate
            if not reasons and normalized_rate is not None:
                is_ghost_b, g_reason = detect_ghost_rate(normalized_rate)
                if not is_ghost_b:
                    is_ghost_b, g_reason = detect_ghost_rate(raw_rate)
                if is_ghost_b:
                    is_ghost = 1
                    ghost_reason = g_reason
                    ghost_count += 1

            if code_mixup_flag and not reasons:
                mixup_count += 1

            if reasons:
                is_valid = 0
                exclusion_reason = "; ".join(reasons)
                excluded_count += 1
                for rsn in reasons:
                    exclusion_counts[rsn] += 1
            else:
                exact_key = (
                    hospital_name.lower(),
                    procedure_code.upper(),
                    code_type.upper(),
                    payer_name.lower(),
                    round(float(raw_rate), 4),
                    methodology,
                    billing_class.lower(),
                    service_setting.lower(),
                    currency.upper(),
                    service_date.lower(),
                )
                if exact_key in seen_exact_keys:
                    is_valid = 0
                    is_duplicate = 1
                    exclusion_reason = "exact_duplicate"
                    duplicate_count += 1
                    exclusion_counts["exact_duplicate"] += 1
                else:
                    seen_exact_keys.add(exact_key)
                    if is_ghost:
                        exclusion_reason = f"ghost_rate: {ghost_reason}"
                    elif code_mixup_flag:
                        exclusion_reason = mixup_note

                    # Medicare & ratio calculations (prefer REAL SQLite CMS inpatient payment if available)
                    if not is_ghost and drg_weight:
                        actual_pay = actual_medicare_map.get((str(h_ccn).zfill(6), str(procedure_code).zfill(3))) if h_ccn else None
                        if actual_pay:
                            medicare_exp = round(actual_pay, 2)
                        else:
                            medicare_exp = compute_medicare_expected_rate(drg_weight, wage_index)
                        if medicare_exp and medicare_exp > 0 and normalized_rate:
                            pct_of_medicare = round((normalized_rate / medicare_exp) * 100.0, 2)
                    if not is_ghost and gross_charge and normalized_rate and normalized_rate > 0:
                        charge_ratio = round(gross_charge / normalized_rate, 2)

                    group_key = _build_group_key(
                        procedure_code, payer_name, billing_class, service_setting, currency
                    )
                    peer_group_key = _build_peer_group_key(
                        procedure_code, payer_name, str(h_region or "unknown"), str(h_teaching or "unknown"), currency
                    )
                    if not is_ghost and not code_mixup_flag:
                        comparable_groups.add(group_key)
                    currency_counts[currency] += 1
                    billing_class_counts[billing_class] += 1
                    service_setting_counts[service_setting] += 1
                    methodology_counts[methodology] += 1
                    code_type_counts[code_type] += 1
                    valid_count += 1

            processed_rows.append(
                (
                    ds_id,
                    raw_record_id,
                    hospital_name or None,
                    procedure_code or None,
                    procedure_name or None,
                    payer_name or None,
                    normalized_rate if normalized_rate is not None else raw_rate,
                    billing_class,
                    service_setting,
                    currency,
                    service_date or None,
                    is_valid,
                    is_duplicate,
                    exclusion_reason,
                    group_key,
                    now,
                    code_type,
                    drg_family,
                    severity_level,
                    severity_rank,
                    methodology,
                    raw_rate,
                    norm_formula,
                    norm_assumed,
                    gross_charge,
                    discounted_cash,
                    median_allowed,
                    allowed_p10,
                    allowed_p90,
                    claim_count,
                    is_ghost,
                    ghost_reason,
                    1 if code_mixup_flag else 0,
                    h_anon_id,
                    h_state,
                    h_region,
                    h_type,
                    h_teaching,
                    wage_index,
                    ccr,
                    drg_weight,
                    gmlos,
                    medicare_exp,
                    pct_of_medicare,
                    charge_ratio,
                    peer_group_key,
                )
            )

        if converted_count > 0:
            warnings.append(
                f"Converted {converted_count} non-case-rate record(s) (per diem / % of charges) onto a $/case basis."
            )
        if ghost_count > 0:
            warnings.append(
                f"Detected {ghost_count} ghost/sentinel placeholder rate(s) (e.g., <= $1 or >= $999,999). "
                "Preserved for audit review and excluded from benchmark medians."
            )
        if mixup_count > 0:
            warnings.append(
                f"Detected {mixup_count} APR-DRG code mix-up record(s). Excluded from MS-DRG peer benchmarks."
            )
        if defaulted_billing_class > 0:
            warnings.append(
                f"{defaulted_billing_class} record(s) lacked billing_class and were isolated as 'unspecified'."
            )
        if defaulted_setting > 0:
            warnings.append(
                f"{defaulted_setting} record(s) lacked service_setting and were isolated as 'unspecified'."
            )
        if defaulted_currency > 0:
            warnings.append(
                f"{defaulted_currency} record(s) lacked currency and defaulted to USD."
            )
        if len(currency_counts) > 1:
            warnings.append(
                f"Multiple currencies detected ({', '.join(sorted(currency_counts.keys()))}). "
                "Records are strictly benchmarked within the same currency only."
            )

        conn.execute("DELETE FROM anomaly_results WHERE dataset_id = ?", (ds_id,))
        conn.execute("DELETE FROM benchmarks WHERE dataset_id = ?", (ds_id,))
        conn.execute("DELETE FROM pricing_records WHERE dataset_id = ?", (ds_id,))

        conn.executemany(
            """
            INSERT INTO pricing_records (
                dataset_id, raw_record_id, hospital_name, procedure_code, procedure_name,
                payer_name, negotiated_rate, billing_class, service_setting, currency,
                service_date, is_valid, is_duplicate, exclusion_reason, group_key, created_at,
                code_type, drg_family, severity_level, severity_rank, methodology,
                raw_negotiated_value, normalization_formula, normalization_assumed,
                gross_charge, discounted_cash_price, median_allowed_amount, allowed_p10,
                allowed_p90, claim_count, is_ghost_rate, ghost_rate_reason, code_mixup_flag,
                hospital_anon_id, hospital_state, hospital_region, hospital_type,
                teaching_status, wage_index, cost_to_charge_ratio, drg_weight, gmlos,
                medicare_expected_rate, pct_of_medicare, charge_to_allowed_ratio, peer_group_key
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            processed_rows,
        )

        quality_summary = {
            "raw_row_count": len(raw_rows),
            "valid_row_count": valid_count,
            "duplicate_count": duplicate_count,
            "excluded_count": excluded_count,
            "ghost_rate_count": ghost_count,
            "code_mixup_count": mixup_count,
            "methodology_converted_count": converted_count,
            "missing_value_counts": dict(missing_counts),
            "exclusion_breakdown": dict(exclusion_counts),
            "currency_counts": dict(currency_counts),
            "billing_class_counts": dict(billing_class_counts),
            "service_setting_counts": dict(service_setting_counts),
            "methodology_counts": dict(methodology_counts),
            "code_type_counts": dict(code_type_counts),
            "comparable_group_count": len(comparable_groups),
            "warnings": warnings,
        }

        conn.execute(
            """
            UPDATE datasets
            SET status = 'preprocessed',
                preprocessed_at = ?,
                valid_row_count = ?,
                duplicate_count = ?,
                excluded_count = ?,
                ghost_rate_count = ?,
                code_mixup_count = ?,
                methodology_converted_count = ?,
                column_mapping_json = ?,
                unmapped_columns_json = ?,
                quality_summary_json = ?
            WHERE id = ?
            """,
            (
                now,
                valid_count,
                duplicate_count,
                excluded_count,
                ghost_count,
                mixup_count,
                converted_count,
                json.dumps(mapping),
                json.dumps(unmapped_columns),
                json.dumps(quality_summary),
                ds_id,
            ),
        )

    return {
        "dataset_id": ds_id,
        "raw_row_count": len(raw_rows),
        "valid_row_count": valid_count,
        "duplicate_count": duplicate_count,
        "excluded_count": excluded_count,
        "ghost_rate_count": ghost_count,
        "code_mixup_count": mixup_count,
        "methodology_converted_count": converted_count,
        "missing_value_counts": dict(missing_counts),
        "exclusion_breakdown": dict(exclusion_counts),
        "currency_counts": dict(currency_counts),
        "billing_class_counts": dict(billing_class_counts),
        "service_setting_counts": dict(service_setting_counts),
        "methodology_counts": dict(methodology_counts),
        "code_type_counts": dict(code_type_counts),
        "comparable_group_count": len(comparable_groups),
        "column_mapping": mapping,
        "warnings": warnings,
        "message": (
            f"Preprocessed {len(raw_rows)} records: {valid_count} valid, "
            f"{duplicate_count} exact duplicates, {excluded_count} invalid excluded, "
            f"{converted_count} $/case converted, {ghost_count} ghost rates, {mixup_count} code mix-ups."
        ),
    }

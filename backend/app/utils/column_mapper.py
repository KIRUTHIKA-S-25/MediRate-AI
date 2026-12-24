"""Flexible column mapping layer for heterogeneous Hospital MRF files (including CMS 2026)."""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

STANDARD_FIELDS: List[str] = [
    "hospital_name",
    "procedure_code",
    "code_type",
    "procedure_name",
    "payer_name",
    "negotiated_rate",
    "methodology",
    "gross_charge",
    "discounted_cash_price",
    "median_allowed_amount",
    "allowed_p10",
    "allowed_p90",
    "claim_count",
    "billing_class",
    "service_setting",
    "currency",
    "service_date",
    "schema_version",
]

REQUIRED_FIELDS: List[str] = [
    "hospital_name",
    "procedure_code",
    "payer_name",
    "negotiated_rate",
]

FIELD_ALIASES: Dict[str, List[str]] = {
    "hospital_name": [
        "hospital_name",
        "hospital",
        "provider_name",
        "provider",
        "facility_name",
        "facility",
        "organization_name",
        "hospital_id",
        "reporting_entity_name",
    ],
    "procedure_code": [
        "procedure_code",
        "ms_drg",
        "ms_drg_code",
        "drg_code",
        "drg",
        "code_1",
        "cpt_code",
        "cpt",
        "hcpcs_code",
        "hcpcs",
        "billing_code",
        "code",
        "service_code",
        "item_code",
    ],
    "code_type": [
        "code_type",
        "code_1_type",
        "billing_code_type",
        "drg_type",
        "procedure_code_type",
    ],
    "procedure_name": [
        "procedure_name",
        "procedure",
        "description",
        "drg_description",
        "service_description",
        "service_name",
        "billing_code_description",
        "item_description",
        "procedure_description",
        "name",
    ],
    "payer_name": [
        "payer_name",
        "payer",
        "insurer",
        "insurer_name",
        "insurance",
        "insurance_name",
        "plan_name",
        "health_plan",
        "carrier",
    ],
    "negotiated_rate": [
        "negotiated_rate",
        "negotiated_price",
        "standard_charge_negotiated_dollar",
        "standard_charge_negotiated_percentage",
        "negotiated_dollar",
        "negotiated_percentage",
        "price",
        "rate",
        "allowed_amount",
        "contracted_rate",
        "standard_charge",
        "amount",
        "charge",
        "cost",
        "fee",
    ],
    "methodology": [
        "methodology",
        "standard_charge_methodology",
        "payment_method",
        "payment_methodology",
        "rate_methodology",
        "negotiated_algorithm",
        "pricing_methodology",
    ],
    "gross_charge": [
        "gross_charge",
        "standard_charge_gross",
        "chargemaster_charge",
        "list_price",
        "gross_price",
    ],
    "discounted_cash_price": [
        "discounted_cash_price",
        "standard_charge_discounted_cash",
        "cash_price",
        "self_pay_price",
    ],
    "median_allowed_amount": [
        "median_allowed_amount",
        "median_allowed",
        "actual_paid_median",
        "median_amount",
        "median_paid",
    ],
    "allowed_p10": [
        "allowed_p10",
        "p10_allowed",
        "tenth_percentile",
        "10th_percentile",
        "allowed_10th_percentile",
    ],
    "allowed_p90": [
        "allowed_p90",
        "p90_allowed",
        "ninetieth_percentile",
        "90th_percentile",
        "allowed_90th_percentile",
    ],
    "claim_count": [
        "claim_count",
        "count",
        "volume",
        "discharges",
        "num_claims",
    ],
    "billing_class": [
        "billing_class",
        "billing_type",
        "claim_type",
        "bill_class",
        "care_class",
        "charge_class",
    ],
    "service_setting": [
        "service_setting",
        "setting",
        "place_of_service",
        "site_of_service",
        "care_setting",
        "delivery_setting",
        "location_type",
    ],
    "currency": [
        "currency",
        "currency_code",
        "curr",
        "iso_currency",
        "monetary_unit",
    ],
    "service_date": [
        "service_date",
        "effective_date",
        "last_updated_on",
        "rate_date",
        "contract_date",
        "date",
        "dos",
        "updated_date",
    ],
    "schema_version": [
        "schema_version",
        "version",
        "cms_schema_version",
        "mrf_version",
    ],
}


def normalize_column_name(col: str) -> str:
    """Normalize arbitrary column header text to snake_case."""
    cleaned = str(col).strip().lower()
    cleaned = cleaned.replace("|", "_")
    cleaned = re.sub(r"[^a-z0-9]+", "_", cleaned)
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned


def detect_cms_schema_version(columns: List[str], file_type: str, sample_rows: Optional[List[dict]] = None) -> str:
    """Detect approximate CMS MRF template layout/version from column headers."""
    if sample_rows:
        for r in sample_rows[:3]:
            sv = str(r.get("schema_version") or "").strip().lower()
            if sv:
                return sv

    norms = [normalize_column_name(c) for c in columns]
    has_2026_paid = any(
        k in n for n in norms for k in ("median_allowed", "allowed_p10", "allowed_p90", "claim_count", "actual_paid")
    )
    has_cms_prefixes = any(n.startswith("standard_charge_") or n.startswith("code_1") for n in norms)
    has_wide_payers = sum(1 for n in norms if "negotiated_dollar" in n and len(n) > 35) >= 2

    if file_type == "json":
        if has_2026_paid:
            return "cms_v3_2026_json"
        if has_cms_prefixes:
            return "cms_v2_json"
        return "generic_json"

    if has_wide_payers:
        return "cms_v2_wide_csv"
    if has_2026_paid:
        return "cms_v3_2026_tall_csv"
    if has_cms_prefixes:
        return "cms_v2_tall_csv"
    return "generic_csv"


def infer_column_mapping(
    columns: List[str],
    user_mapping: Optional[Dict[str, str]] = None,
) -> Tuple[Dict[str, str], List[str], List[str]]:
    """
    Map incoming dataset column names to canonical MediRate AI field names.

    Returns (mapping, missing_required, unmapped_columns).
    """
    norm_to_raw: Dict[str, str] = {}
    for col in columns:
        norm = normalize_column_name(col)
        if norm and norm not in norm_to_raw:
            norm_to_raw[norm] = col

    mapping: Dict[str, str] = {}
    used_sources = set()

    if user_mapping:
        for k, v in user_mapping.items():
            if k in STANDARD_FIELDS and v in columns:
                mapping[k] = v
                used_sources.add(v)
            elif v in STANDARD_FIELDS and k in columns:
                mapping[v] = k
                used_sources.add(k)

    for std_field in STANDARD_FIELDS:
        if std_field in mapping:
            continue
        for alias in FIELD_ALIASES[std_field]:
            if alias in norm_to_raw and norm_to_raw[alias] not in used_sources:
                mapping[std_field] = norm_to_raw[alias]
                used_sources.add(norm_to_raw[alias])
                break

    # Substring fallback for CMS-style long headers
    for std_field in STANDARD_FIELDS:
        if std_field in mapping:
            continue
        for norm, raw in norm_to_raw.items():
            if raw in used_sources:
                continue
            if std_field == "negotiated_rate" and (
                "negotiated" in norm and ("dollar" in norm or "rate" in norm or "price" in norm)
            ):
                mapping[std_field] = raw
                used_sources.add(raw)
                break
            if std_field == "procedure_code" and (
                "billing_code" in norm or "ms_drg" in norm or "cpt" in norm or "hcpcs" in norm
            ):
                mapping[std_field] = raw
                used_sources.add(raw)
                break
            if std_field == "hospital_name" and (
                "hospital" in norm or "provider" in norm or "facility" in norm
            ):
                mapping[std_field] = raw
                used_sources.add(raw)
                break
            if std_field == "payer_name" and ("payer" in norm or "insurer" in norm):
                mapping[std_field] = raw
                used_sources.add(raw)
                break

    missing_required = [f for f in REQUIRED_FIELDS if f not in mapping]
    unmapped_columns = [c for c in columns if c not in used_sources]
    return mapping, missing_required, unmapped_columns

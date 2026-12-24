"""PS2-specific normalization helpers: code types, payment methodologies, and ghost rates."""

from __future__ import annotations

import re
from typing import Any, Dict, Optional, Tuple

from app.services.cms_reference_service import get_drg_info
from app.utils.config import (
    DEFAULT_PER_DIEM_GMLOS_FALLBACK,
    GHOST_RATE_HIGH_THRESHOLD,
    GHOST_RATE_LOW_THRESHOLD,
)


def normalize_methodology(raw_value: Any, procedure_code: str = "") -> str:
    """Map free-text CMS methodology names to canonical payment methodology identifiers."""
    text = str(raw_value or "").strip().lower()
    if not text:
        return "case_rate"
    if "per_diem" in text or "per diem" in text or "daily" in text:
        return "per_diem"
    if "percent" in text or "%" in text or "pct" in text or "charge" in text:
        return "percent_of_charges"
    if "case" in text or "drg" in text or "fixed" in text or "flat" in text:
        return "case_rate"
    if "fee" in text or "schedule" in text:
        return "fee_schedule"
    return "other"


def detect_code_type(raw_code_type: Any, procedure_code: str, procedure_name: str = "") -> Tuple[str, bool, Optional[str]]:
    """
    Determine canonical code_type (MS-DRG, APR-DRG, CPT, HCPCS, OTHER) and flag
    APR-DRG vs MS-DRG mix-ups when detected inside an inpatient DRG context.

    Returns (code_type, code_mixup_flag, mixup_note).
    """
    code = str(procedure_code or "").strip().upper()
    raw_t = str(raw_code_type or "").strip().upper().replace("_", "-")
    name_u = str(procedure_name or "").upper()

    if "APR" in raw_t or "APR-DRG" in name_u or "APR DRG" in name_u:
        return "APR-DRG", True, "APR-DRG code detected; cannot be directly compared to MS-DRG benchmarks."
    if "MS-DRG" in raw_t or "MSDRG" in raw_t or raw_t == "DRG":
        return "MS-DRG", False, None
    if "CPT" in raw_t:
        return "CPT", False, None
    if "HCPCS" in raw_t:
        return "HCPCS", False, None

    # Heuristic fallback when code_type column is absent
    if code.isdigit() and len(code) <= 3:
        if get_drg_info(code):
            return "MS-DRG", False, None
        return "MS-DRG", False, None
    if code.isdigit() and len(code) == 5:
        return "CPT", False, None
    if re.match(r"^[A-Z]\d{4}$", code):
        return "HCPCS", False, None
    return "OTHER", False, None


def detect_ghost_rate(rate: Optional[float]) -> Tuple[bool, Optional[str]]:
    """
    Identify sentinel/placeholder 'ghost' rates common in hospital MRFs
    (e.g., $0.01, $1.00, $999,999, $9,999,999).
    """
    if rate is None:
        return False, None
    if rate <= 0:
        return True, "non_positive_rate"
    if rate <= GHOST_RATE_LOW_THRESHOLD:
        return True, f"ghost_low_sentinel_<=${GHOST_RATE_LOW_THRESHOLD:g}"
    if rate >= GHOST_RATE_HIGH_THRESHOLD:
        return True, f"ghost_high_sentinel_>=${GHOST_RATE_HIGH_THRESHOLD:,.0f}"
    # Common repeated-9 placeholder values such as 99999.99 or 999999
    if rate in {99999.0, 99999.99, 999999.0, 999999.99, 9999999.0, 99999999.0}:
        return True, "ghost_repeated_nine_sentinel"
    return False, None


def normalize_to_case_rate(
    raw_rate: Optional[float],
    methodology: str,
    gross_charge: Optional[float],
    gmlos: Optional[float],
) -> Tuple[Optional[float], str, bool, Optional[str]]:
    """
    Convert case_rate, per_diem, and percent_of_charges onto a comparable $/case basis.

    Returns (normalized_case_rate, formula_text, assumption_used, conversion_error).
    """
    if raw_rate is None:
        return None, "missing_rate", False, "missing_negotiated_rate"

    if methodology == "case_rate" or methodology == "fee_schedule":
        return round(float(raw_rate), 2), f"case_rate = ${raw_rate:,.2f}", False, None

    if methodology == "per_diem":
        if gmlos and gmlos > 0:
            norm = round(float(raw_rate) * float(gmlos), 2)
            return norm, f"per_diem (${raw_rate:,.2f}) × GMLOS ({gmlos:.1f} days)", False, None
        norm = round(float(raw_rate) * DEFAULT_PER_DIEM_GMLOS_FALLBACK, 2)
        return (
            norm,
            f"per_diem (${raw_rate:,.2f}) × default GMLOS ({DEFAULT_PER_DIEM_GMLOS_FALLBACK:.1f} days assumed)",
            True,
            None,
        )

    if methodology == "percent_of_charges":
        if not gross_charge or gross_charge <= 0:
            return (
                None,
                "percent_of_charges requires gross_charge to convert to $/case",
                True,
                "missing_gross_charge_for_pct_conversion",
            )
        pct_ratio = float(raw_rate) if 0 < raw_rate <= 1.0 else float(raw_rate) / 100.0
        pct_display = pct_ratio * 100.0
        norm = round(pct_ratio * float(gross_charge), 2)
        assumed = 0 < raw_rate <= 1.0
        note = f"{pct_display:.2f}% × gross_charge (${gross_charge:,.2f})"
        if assumed:
            note += " (decimal ratio assumed)"
        return norm, note, assumed, None

    return round(float(raw_rate), 2), f"unconverted ({methodology}): ${raw_rate:,.2f}", True, None

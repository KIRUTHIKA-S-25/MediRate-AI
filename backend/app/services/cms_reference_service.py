"""SQLite-backed CMS reference lookup service with fuzzy hospital name matching.

Reads directly from SQLite tables (`cms_drg_weights`, `cms_hospital_info`,
`cms_medicare_inpatient`) rather than static CSV mocks.
"""

from __future__ import annotations

import difflib
from typing import Any, Dict, List, Optional

from app.models.database import db_session
from app.services.cms_db_service import normalize_hospital_name, seed_cms_reference_tables_if_empty
from app.utils.config import (
    MEDICARE_BASE_RATE,
    MEDICARE_LABOR_SHARE,
    MEDICARE_NON_LABOR_SHARE,
)


def _load_drg_map() -> Dict[str, Dict[str, Any]]:
    seed_cms_reference_tables_if_empty()
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM cms_drg_weights").fetchall()
    return {
        str(r["ms_drg"]).zfill(3): {
            "ms_drg": str(r["ms_drg"]).zfill(3),
            "drg_family": r["drg_family"],
            "severity_level": r["severity_level"],
            "severity_rank": int(r["severity_rank"] or 1),
            "description": r["description"],
            "drg_weight": float(r["drg_weight"]),
            "gmlos": float(r["gmlos"]) if r["gmlos"] is not None else None,
            "amlos": float(r["amlos"]) if r["amlos"] is not None else None,
            "is_top_drg": bool(r["is_top_drg"]),
            "fiscal_year": r["fiscal_year"],
            "data_source": r["data_source"],
            "is_reference_sample": bool(r["is_reference_sample"]),
        }
        for r in rows
    }


def _load_hospital_list() -> List[Dict[str, Any]]:
    seed_cms_reference_tables_if_empty()
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM cms_hospital_info").fetchall()
    return [dict(r) for r in rows]


def load_drg_reference() -> Dict[str, Dict[str, Any]]:
    return _load_drg_map()


def load_hospital_metadata() -> Dict[str, Dict[str, Any]]:
    rows = _load_hospital_list()
    return {str(r["hospital_name"]).lower(): r for r in rows}


def get_drg_info(code: str) -> Optional[Dict[str, Any]]:
    clean = str(code or "").strip()
    if not clean.isdigit():
        return None
    target = clean.zfill(3)
    with db_session() as conn:
        r = conn.execute("SELECT * FROM cms_drg_weights WHERE ms_drg = ?", (target,)).fetchone()
    if not r:
        return None
    return {
        "ms_drg": str(r["ms_drg"]).zfill(3),
        "drg_family": r["drg_family"],
        "severity_level": r["severity_level"],
        "severity_rank": int(r["severity_rank"] or 1),
        "description": r["description"],
        "drg_weight": float(r["drg_weight"]),
        "gmlos": float(r["gmlos"]) if r["gmlos"] is not None else None,
        "amlos": float(r["amlos"]) if r["amlos"] is not None else None,
        "is_top_drg": bool(r["is_top_drg"]),
        "fiscal_year": r["fiscal_year"],
        "data_source": r["data_source"],
        "is_reference_sample": bool(r["is_reference_sample"]),
    }


def get_hospital_meta(
    hospital_name: str,
    fallback_index: Optional[int] = None,
    cached_hospitals: Optional[List[Dict[str, Any]]] = None,
    ccn_hint: Optional[str] = None,
    state_hint: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Match hospital against SQLite `cms_hospital_info` using:
      1. Exact CCN (Facility ID) match when available
      2. Exact name (state-scoped if provided)
      3. Normalized fuzzy matching (cutoff 0.86, state-scoped if provided)
    """
    hospitals = cached_hospitals if cached_hospitals is not None else _load_hospital_list()
    exact = None
    match_type = "unmatched"
    match_score = 0.0

    if ccn_hint:
        ccn_clean = str(ccn_hint).strip().zfill(6)
        exact = next((h for h in hospitals if str(h.get("ccn", "")).zfill(6) == ccn_clean), None)
        if exact:
            match_type = "ccn_exact"
            match_score = 1.0

    pool = hospitals
    if state_hint:
        st_u = str(state_hint).strip().upper()
        st_pool = [h for h in hospitals if str(h.get("state") or "").upper() == st_u]
        if st_pool:
            pool = st_pool

    raw_lower = str(hospital_name or "").strip().lower()
    norm_target = normalize_hospital_name(hospital_name)

    if not exact:
        exact = next((h for h in pool if str(h["hospital_name"]).lower() == raw_lower), None)
        if exact:
            match_type = "name_exact"
            match_score = 1.0
    if not exact and norm_target:
        exact = next((h for h in pool if h.get("normalized_name") == norm_target), None)
        if exact:
            match_type = "normalized_exact"
            match_score = 0.98
    if not exact and norm_target and len(norm_target) >= 4:
        norm_map = {h["normalized_name"]: h for h in pool if h.get("normalized_name")}
        matches = difflib.get_close_matches(norm_target, list(norm_map.keys()), n=1, cutoff=0.84)
        if matches:
            exact = norm_map[matches[0]]
            match_type = "fuzzy"
            match_score = round(difflib.SequenceMatcher(None, norm_target, matches[0]).ratio(), 3)

    if exact:
        return {
            "hospital_name": exact["hospital_name"],
            "anon_id": exact.get("anon_id") or (f"Hospital {fallback_index:02d}" if fallback_index else "Hospital XX"),
            "ccn": exact.get("ccn", ""),
            "state": exact.get("state") or "Unknown",
            "region": exact.get("region") or "Unknown",
            "city": exact.get("city") or "",
            "hospital_type": exact.get("hospital_type") or "Unknown",
            "ownership": exact.get("ownership") or "Unknown",
            "teaching_status": exact.get("teaching_status") or "Unknown",
            "wage_index": float(exact["wage_index"]) if exact.get("wage_index") else 1.0,
            "cost_to_charge_ratio": float(exact["cost_to_charge_ratio"]) if exact.get("cost_to_charge_ratio") is not None else None,
            "cms_rating": exact.get("cms_rating"),
            "is_reference_sample": bool(exact.get("is_reference_sample")),
            "matched_source": exact.get("data_source", "sqlite"),
            "match_type": match_type,
            "match_score": match_score,
        }

    return {
        "hospital_name": hospital_name,
        "anon_id": f"Hospital {fallback_index:02d}" if fallback_index else "Hospital XX",
        "ccn": "",
        "state": "Unknown",
        "region": "Unknown",
        "city": "",
        "hospital_type": "Unknown",
        "ownership": "Unknown",
        "teaching_status": "Unknown",
        "wage_index": 1.0,
        "cost_to_charge_ratio": None,
        "cms_rating": None,
        "is_reference_sample": False,
        "matched_source": "unmatched",
        "match_type": "unmatched",
        "match_score": 0.0,
    }


def get_actual_medicare_payment(ccn: str, ms_drg: str) -> Optional[Dict[str, Any]]:
    """Look up real CMS Medicare Inpatient payment record in SQLite if synced."""
    if not ccn or not ms_drg:
        return None
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT avg_medicare_payments, avg_total_payments, avg_covered_charges,
                   total_discharges, data_year, data_source
            FROM cms_medicare_inpatient
            WHERE ccn = ? AND ms_drg = ?
            ORDER BY data_year DESC
            LIMIT 1
            """,
            (str(ccn).zfill(6), str(ms_drg).zfill(3)),
        ).fetchone()
    return dict(row) if row else None


def compute_medicare_expected_rate(
    drg_weight: Optional[float],
    wage_index: Optional[float] = 1.0,
    base_rate: float = MEDICARE_BASE_RATE,
) -> Optional[float]:
    if drg_weight is None or drg_weight <= 0:
        return None
    wi = float(wage_index) if (wage_index and wage_index > 0) else 1.0
    adjusted_base = (MEDICARE_LABOR_SHARE * base_rate * wi) + (MEDICARE_NON_LABOR_SHARE * base_rate)
    return round(float(drg_weight) * adjusted_base, 2)


def get_all_reference_tables() -> Dict[str, Any]:
    drgs = sorted(_load_drg_map().values(), key=lambda x: x["ms_drg"])
    hospitals = _load_hospital_list()
    hospitals.sort(key=lambda x: (int(bool(x.get("is_reference_sample"))), str(x.get("state") or ""), str(x.get("hospital_name") or "")))
    return {
        "medicare_parameters": {
            "base_rate": MEDICARE_BASE_RATE,
            "labor_share": MEDICARE_LABOR_SHARE,
            "non_labor_share": MEDICARE_NON_LABOR_SHARE,
            "formula": "DRG_weight * (0.683 * base_rate * wage_index + 0.317 * base_rate)",
        },
        "ms_drg_weights": drgs,
        "hospital_metadata": hospitals[:200],
        "hospital_total_count": len(hospitals),
    }

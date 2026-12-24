"""CMS reference dataset parsers and DuckDB loaders.

Loads:
1. CMS IPPS Table 5 -> dim_drg_reference (with derived severity_family and severity_tier)
2. CMS Medicare Inpatient Hospitals by Provider & Service -> dim_medicare_provider_drg
3. CMS Hospital General Information -> dim_hospitals
4. CMS HCRIS Cost Reports / IPPS Impact File -> dim_hospitals enrichment
"""

from __future__ import annotations

import argparse
import csv
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable, Sequence

import duckdb

from config.settings import get_settings
from src.acquisition.curate_cohort import DEFAULT_MANIFEST_PATH, normalize_ccn, read_manifest_csv
from src.db.schema import get_connection, initialize_database


def _norm_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(key).strip().lower()).strip("_")


def _lookup(row: dict[str, Any], candidates: Sequence[str]) -> Any:
    norm_row = {_norm_key(k): v for k, v in row.items()}
    for cand in candidates:
        val = norm_row.get(_norm_key(cand))
        if val is not None and str(val).strip() != "":
            return val
    return None


def _to_float(val: Any) -> float | None:
    if val is None:
        return None
    text = str(val).strip().replace("$", "").replace(",", "")
    if text.lower() in {"", "nan", "none", "null", "n/a", "not available", "*", "."}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _to_int(val: Any) -> int | None:
    num = _to_float(val)
    return int(round(num)) if num is not None else None


def _to_bool(val: Any) -> bool | None:
    if val is None:
        return None
    text = str(val).strip().lower()
    if text in {"yes", "y", "true", "1"}:
        return True
    if text in {"no", "n", "false", "0"}:
        return False
    return None


def _extract_ms_drg(raw_val: Any) -> str | None:
    text = str(raw_val or "").strip()
    if not text:
        return None
    match = re.match(r"^(\d{1,3})\b", text)
    if match:
        return match.group(1).zfill(3)
    digits = re.sub(r"[^0-9]", "", text)
    if digits and len(digits) <= 3:
        return digits.zfill(3)
    return None


def derive_severity_tier(description: str) -> tuple[str, int]:
    """Derive MS-DRG severity tier (MCC > CC > Without CC/MCC) and numeric rank."""
    upper = re.sub(r"\s+", " ", str(description or "").upper()).strip()
    if re.search(r"\b(W/O|WITHOUT)\s+(CC/MCC|MCC|CC)\b", upper):
        return "Without CC/MCC", 1
    if re.search(r"\b(W|WITH)\s+CC/MCC\b", upper):
        return "CC/MCC", 2
    if re.search(r"\b(W|WITH)\s+MCC\b", upper):
        return "MCC", 3
    if re.search(r"\b(W|WITH)\s+CC\b", upper):
        return "CC", 2
    return "Standard", 1


def _clinical_stem(description: str) -> str:
    """Strip trailing severity qualifier from an MS-DRG description for family grouping."""
    upper = re.sub(r"\s+", " ", str(description or "").upper()).strip()
    stem = re.sub(
        r"\s+\b(W/O|WITHOUT|W|WITH)\s+(CC/MCC|MCC|CC)(\s+OR\s+.*)?$",
        "",
        upper,
    ).strip()
    return stem or upper


def assign_severity_families(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group MS-DRGs sharing a clinical stem + MDC into severity_family ranges (e.g., 871-872)."""
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row.get("severity_family"):
            continue
        stem = _clinical_stem(row["description"])
        mdc = str(row.get("mdc") or "")
        grouped[(mdc, stem)].append(row)

    for items in grouped.values():
        items.sort(key=lambda r: int(r["ms_drg"]))
        # Split into contiguous clusters (e.g., 064,065,066 or 871,872) so unrelated codes don't merge
        clusters: list[list[dict[str, Any]]] = []
        for item in items:
            code_num = int(item["ms_drg"])
            if not clusters or code_num - int(clusters[-1][-1]["ms_drg"]) > 1:
                clusters.append([item])
            else:
                clusters[-1].append(item)
        for cluster in clusters:
            fam = (
                f"{cluster[0]['ms_drg']}-{cluster[-1]['ms_drg']}"
                if len(cluster) > 1
                else cluster[0]["ms_drg"]
            )
            for item in cluster:
                item["severity_family"] = fam
    return rows


def _open_dict_reader_skipping_banner(
    fh: Any,
    delimiter: str,
    header_markers: tuple[str, ...],
    max_scan_rows: int = 10,
) -> csv.DictReader:
    """Advance past pre-header banner records in official CMS tab/csv files."""
    scanner = csv.reader(fh, delimiter=delimiter)
    header_idx = 0
    for idx, row in enumerate(scanner):
        if idx >= max_scan_rows:
            break
        normalized_cells = {_norm_key(str(cell)) for cell in row if str(cell).strip()}
        if any(marker in normalized_cells for marker in header_markers):
            header_idx = idx
            break
    fh.seek(0)
    dict_reader = csv.DictReader(fh, delimiter=delimiter)
    if header_idx > 0:
        for _ in range(header_idx):
            next(dict_reader.reader, None)
        dict_reader.fieldnames = next(dict_reader.reader, None)
    return dict_reader


def _detect_delimiter(file_path: Path) -> str:
    """Detect tab vs comma delimiter from file header lines."""
    if file_path.suffix.lower() == ".tsv":
        return "\t"
    with file_path.open("r", encoding="utf-8-sig", errors="replace") as fh:
        sample = fh.read(4096)
    if sample.count("\t") >= sample.count(","):
        return "\t"
    return ","


def parse_ipps_table5(file_path: Path | str, fiscal_year: str = "FY2025") -> list[dict[str, Any]]:
    """Parse CMS IPPS Table 5 CSV/TSV into normalized MS-DRG reference records."""
    file_path = Path(file_path)
    settings = get_settings()
    target_set = set(settings.primary_target_drgs) | {
        item.ms_drg for item in settings.target_drg_catalog
    }
    delimiter = _detect_delimiter(file_path)
    parsed: list[dict[str, Any]] = []
    with file_path.open("r", encoding="utf-8-sig", errors="replace") as fh:
        reader = _open_dict_reader_skipping_banner(
            fh,
            delimiter=delimiter,
            header_markers=("ms_drg", "ms-drg", "drg", "drg_code", "ms_drg_code"),
        )
        for raw_row in reader:
            ms_drg = _extract_ms_drg(
                _lookup(raw_row, ["ms_drg", "ms-drg", "drg", "drg_code", "ms_drg_code", "drg_cd"])
            )
            if not ms_drg:
                continue
            weight = _to_float(
                _lookup(
                    raw_row,
                    [
                        "relative_weight",
                        "weights_10_cap_applied",
                        "weights_before_cap",
                        "weights",
                        "drg_weight",
                        "final_weight",
                        "relative_weighting_factor",
                    ],
                )
            )
            if weight is None or weight <= 0:
                continue
            desc = str(
                _lookup(raw_row, ["description", "ms_drg_title", "ms-drg title", "title", "drg_description"])
                or f"MS-DRG {ms_drg}"
            ).strip()
            mdc_raw = _lookup(raw_row, ["mdc", "major_diagnostic_category"])
            mdc = str(mdc_raw).strip().zfill(2) if mdc_raw is not None and str(mdc_raw).strip().isdigit() else (str(mdc_raw).strip() if mdc_raw else None)
            drg_type_raw = _lookup(raw_row, ["drg_type", "type", "med_surg"])
            drg_type = str(drg_type_raw).strip().upper() if drg_type_raw else None
            gmlos = _to_float(_lookup(raw_row, ["gmlos", "geometric_mean_los", "geometric_mean_length_of_stay", "geom_los"]))
            amlos = _to_float(_lookup(raw_row, ["amlos", "arithmetic_mean_los", "arithmetic_mean_length_of_stay", "arith_los"]))
            explicit_family = _lookup(raw_row, ["severity_family", "drg_family", "family"])
            explicit_tier = _lookup(raw_row, ["severity_tier", "severity_level"])
            explicit_rank = _to_int(_lookup(raw_row, ["severity_rank"]))
            derived_tier, derived_rank = derive_severity_tier(desc)
            fy = str(_lookup(raw_row, ["fiscal_year", "fy"]) or fiscal_year).strip()

            parsed.append(
                {
                    "ms_drg": ms_drg,
                    "mdc": mdc,
                    "drg_type": drg_type,
                    "description": desc,
                    "relative_weight": round(weight, 4),
                    "gmlos": round(gmlos, 2) if gmlos is not None else None,
                    "amlos": round(amlos, 2) if amlos is not None else None,
                    "severity_family": str(explicit_family).strip() if explicit_family else None,
                    "severity_tier": str(explicit_tier).strip() if explicit_tier else derived_tier,
                    "severity_rank": explicit_rank if explicit_rank is not None else derived_rank,
                    "fiscal_year": fy,
                    "is_target_drg": ms_drg in target_set,
                    "source_note": f"CMS IPPS Table 5 ({file_path.name})",
                }
            )

    return assign_severity_families(parsed)


def load_ipps_table5(
    file_path: Path,
    db_path: Path | str | None = None,
    fiscal_year: str = "FY2025",
) -> int:
    """Load parsed CMS IPPS Table 5 records into dim_drg_reference."""
    initialize_database(db_path)
    records = parse_ipps_table5(file_path, fiscal_year=fiscal_year)
    if not records:
        return 0

    conn = get_connection(db_path)
    try:
        conn.executemany(
            """
            INSERT OR REPLACE INTO dim_drg_reference (
                ms_drg, mdc, drg_type, description, relative_weight,
                gmlos, amlos, severity_family, severity_tier, severity_rank,
                fiscal_year, is_target_drg, source_note
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    r["ms_drg"],
                    r["mdc"],
                    r["drg_type"],
                    r["description"],
                    r["relative_weight"],
                    r["gmlos"],
                    r["amlos"],
                    r["severity_family"],
                    r["severity_tier"],
                    r["severity_rank"],
                    r["fiscal_year"],
                    r["is_target_drg"],
                    r["source_note"],
                )
                for r in records
            ],
        )
    finally:
        conn.close()
    return len(records)


def _derive_teaching_status(
    explicit_status: Any,
    ime_val: float | None,
    irb_val: float | None,
) -> str | None:
    if explicit_status is not None and str(explicit_status).strip():
        return str(explicit_status).strip()
    ratio = irb_val if irb_val is not None else ime_val
    if ratio is None:
        return None
    if ratio >= 0.25:
        return "Major Teaching"
    if ratio > 0:
        return "Teaching"
    return "Non-Teaching"


def load_hospital_general_info(
    file_path: Path,
    db_path: Path | str | None = None,
    states: set[str] | None = None,
    ccns: set[str] | None = None,
    is_synthetic: bool = False,
) -> int:
    """Load CMS Hospital General Information into dim_hospitals with sequential hospital_anon_id."""
    initialize_database(db_path)
    norm_states = {s.strip().upper() for s in states} if states else None
    norm_ccns = {normalize_ccn(c) for c in ccns} if ccns else None

    parsed_rows: list[dict[str, Any]] = []
    with file_path.open("r", encoding="utf-8-sig", errors="replace") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            raw_ccn = _lookup(row, ["ccn", "facility_id", "provider_id", "rndrng_prvdr_ccn"])
            name = _lookup(row, ["hospital_name", "facility_name", "provider_name"])
            if not raw_ccn or not name:
                continue
            ccn = normalize_ccn(raw_ccn)
            state = str(_lookup(row, ["state", "rndrng_prvdr_state_abrvtn"]) or "").strip().upper() or None
            if norm_states and state not in norm_states:
                continue
            if norm_ccns and ccn not in norm_ccns:
                continue

            parsed_rows.append(
                {
                    "hospital_id": f"H_{ccn}",
                    "ccn": ccn,
                    "hospital_name": str(name).strip(),
                    "address": str(_lookup(row, ["address"]) or "").strip() or None,
                    "city": str(_lookup(row, ["city", "citytown", "rndrng_prvdr_city"]) or "").strip() or None,
                    "zip_code": str(_lookup(row, ["zip_code", "zip", "rndrng_prvdr_zip5"]) or "").strip() or None,
                    "state": state,
                    "hospital_type": str(_lookup(row, ["hospital_type", "type"]) or "").strip() or None,
                    "ownership": str(_lookup(row, ["ownership", "hospital_ownership"]) or "").strip() or None,
                    "overall_rating": _to_int(_lookup(row, ["overall_rating", "hospital_overall_rating", "cms_rating"])),
                    "emergency_services": _to_bool(_lookup(row, ["emergency_services"])),
                    "teaching_status": str(_lookup(row, ["teaching_status"]) or "").strip() or None,
                    "wage_index": _to_float(_lookup(row, ["wage_index"])),
                    "ccr": _to_float(_lookup(row, ["ccr", "cost_to_charge_ratio"])),
                    "bed_count": _to_int(_lookup(row, ["bed_count", "beds", "number_of_beds"])),
                    "cbsa": str(_lookup(row, ["cbsa"]) or "").strip() or None,
                    "cbsa_name": str(_lookup(row, ["cbsa_name"]) or "").strip() or None,
                    "is_synthetic": is_synthetic,
                }
            )

    if not parsed_rows:
        return 0

    conn = get_connection(db_path)
    try:
        existing = conn.execute(
            "SELECT ccn, hospital_anon_id FROM dim_hospitals"
        ).fetchall()
        ccn_to_anon = {row[0]: row[1] for row in existing if row[0]}
        next_idx = len(ccn_to_anon) + 1

        upserts = []
        for item in parsed_rows:
            anon_id = ccn_to_anon.get(item["ccn"])
            if not anon_id:
                anon_id = f"HOSP_{next_idx:03d}"
                ccn_to_anon[item["ccn"]] = anon_id
                next_idx += 1
            upserts.append(
                (
                    item["hospital_id"],
                    item["ccn"],
                    item["hospital_name"],
                    anon_id,
                    item["address"],
                    item["city"],
                    item["zip_code"],
                    item["state"],
                    item["cbsa"],
                    item["cbsa_name"],
                    item["hospital_type"],
                    item["ownership"],
                    item["teaching_status"],
                    item["bed_count"],
                    item["wage_index"],
                    item["ccr"],
                    item["overall_rating"],
                    item["emergency_services"],
                    item["is_synthetic"],
                )
            )

        conn.executemany(
            """
            INSERT INTO dim_hospitals (
                hospital_id, ccn, hospital_name, hospital_anon_id,
                address, city, zip_code, state, cbsa, cbsa_name,
                hospital_type, ownership, teaching_status, bed_count,
                wage_index, ccr, overall_rating, emergency_services, is_synthetic
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (ccn) DO UPDATE SET
                hospital_name = EXCLUDED.hospital_name,
                address = COALESCE(EXCLUDED.address, dim_hospitals.address),
                city = COALESCE(EXCLUDED.city, dim_hospitals.city),
                zip_code = COALESCE(EXCLUDED.zip_code, dim_hospitals.zip_code),
                state = COALESCE(EXCLUDED.state, dim_hospitals.state),
                cbsa = COALESCE(EXCLUDED.cbsa, dim_hospitals.cbsa),
                cbsa_name = COALESCE(EXCLUDED.cbsa_name, dim_hospitals.cbsa_name),
                hospital_type = COALESCE(EXCLUDED.hospital_type, dim_hospitals.hospital_type),
                ownership = COALESCE(EXCLUDED.ownership, dim_hospitals.ownership),
                teaching_status = COALESCE(EXCLUDED.teaching_status, dim_hospitals.teaching_status),
                bed_count = COALESCE(EXCLUDED.bed_count, dim_hospitals.bed_count),
                wage_index = COALESCE(EXCLUDED.wage_index, dim_hospitals.wage_index),
                ccr = COALESCE(EXCLUDED.ccr, dim_hospitals.ccr),
                overall_rating = COALESCE(EXCLUDED.overall_rating, dim_hospitals.overall_rating),
                emergency_services = COALESCE(EXCLUDED.emergency_services, dim_hospitals.emergency_services),
                updated_at = now()
            """,
            upserts,
        )
    finally:
        conn.close()
    return len(upserts)


def load_hcris_and_impact(
    file_path: Path,
    db_path: Path | str | None = None,
) -> int:
    """Enrich dim_hospitals with wage_index, teaching_status/IME, CCR, bed_count, and CBSA."""
    initialize_database(db_path)
    updates: list[tuple[Any, ...]] = []

    delimiter = _detect_delimiter(file_path)
    with file_path.open("r", encoding="utf-8-sig", errors="replace") as fh:
        reader = _open_dict_reader_skipping_banner(
            fh,
            delimiter=delimiter,
            header_markers=("ccn", "provider_ccn", "provider_number", "prvdr_num", "facility_id", "provider_id"),
        )
        for row in reader:
            raw_ccn = _lookup(
                row,
                ["ccn", "provider_ccn", "provider_number", "prvdr_num", "facility_id", "provider_id"],
            )
            if not raw_ccn:
                continue
            ccn = normalize_ccn(raw_ccn)
            wage_index = _to_float(
                _lookup(
                    row,
                    [
                        "wage_index",
                        "fy_2025_wage_index",
                        "fy_2024_wage_index",
                        "wi",
                        "actual_geographic_wi",
                        "post_reclass_wi",
                    ],
                )
            )
            ccr = _to_float(_lookup(row, ["ccr", "cost_to_charge_ratio", "operating_ccr"]))
            if ccr is None:
                total_costs = _to_float(_lookup(row, ["total_costs", "tot_costs"]))
                total_charges = _to_float(_lookup(row, ["total_charges", "tot_charges"]))
                if total_costs and total_charges and total_charges > 0:
                    ccr = round(total_costs / total_charges, 4)

            ime = _to_float(_lookup(row, ["ime", "operating_ime", "tchop", "ime_adjustment", "ime_factor"]))
            dsh = _to_float(_lookup(row, ["dsh", "operating_dsh", "dshopp", "dsh_adjustment", "dsh_factor"]))
            irb = _to_float(_lookup(row, ["irb", "interns_and_residents_to_beds", "resident_to_bed_ratio"]))
            teaching_status = _derive_teaching_status(
                _lookup(row, ["teaching_status", "teaching"]),
                ime,
                irb,
            )
            urban_rural = str(_lookup(row, ["urban_rural", "urgeo", "urban_rural_indicator"]) or "").strip() or None
            bed_count = _to_int(_lookup(row, ["bed_count", "beds", "number_of_beds"]))
            cbsa = (
                str(
                    _lookup(
                        row,
                        ["cbsa", "cbsa_code", "geographic_labor_market_area", "actual_geographic_location_cbsa"],
                    )
                    or ""
                ).strip()
                or None
            )
            cbsa_name = str(_lookup(row, ["cbsa_name", "cbsa_title"]) or "").strip() or None

            updates.append(
                (wage_index, ccr, teaching_status, urban_rural, bed_count, cbsa, cbsa_name, ime, dsh, ccn)
            )

    if not updates:
        return 0

    conn = get_connection(db_path)
    try:
        existing_ccns = {
            row[0] for row in conn.execute("SELECT ccn FROM dim_hospitals WHERE ccn IS NOT NULL").fetchall()
        }
        matched_updates = [u for u in updates if u[-1] in existing_ccns]
        if matched_updates:
            conn.executemany(
                """
                UPDATE dim_hospitals SET
                    wage_index = COALESCE(?, wage_index),
                    ccr = COALESCE(?, ccr),
                    teaching_status = COALESCE(?, teaching_status),
                    urban_rural = COALESCE(?, urban_rural),
                    bed_count = COALESCE(?, bed_count),
                    cbsa = COALESCE(?, cbsa),
                    cbsa_name = COALESCE(?, cbsa_name),
                    ime_factor = COALESCE(?, ime_factor),
                    dsh_factor = COALESCE(?, dsh_factor),
                    updated_at = now()
                WHERE ccn = ?
                """,
                matched_updates,
            )
    finally:
        conn.close()
    return len(matched_updates)


def load_medicare_provider_drg(
    file_path: Path,
    db_path: Path | str | None = None,
    fiscal_year: str = "FY2024",
    states: set[str] | None = None,
    ccns: set[str] | None = None,
    target_drgs: set[str] | None = None,
    top_n_national_drgs: int | None = 15,
    source_dataset: str | None = None,
) -> dict[str, Any]:
    """Load CMS Medicare Inpatient Hospitals by Provider & Service filtered to curated cohort + top DRGs."""
    initialize_database(db_path)
    norm_states = {s.strip().upper() for s in states} if states else None
    norm_ccns = {normalize_ccn(c) for c in ccns} if ccns else None
    explicit_drgs = {_extract_ms_drg(d) for d in (target_drgs or set())} - {None}

    national_discharges: dict[str, int] = defaultdict(int)
    national_spend: dict[str, float] = defaultdict(float)
    candidate_rows: list[dict[str, Any]] = []

    with file_path.open("r", encoding="utf-8-sig", errors="replace") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            raw_ccn = _lookup(row, ["provider_ccn", "rndrng_prvdr_ccn", "provider_id", "ccn"])
            raw_drg = _lookup(row, ["ms_drg", "drg_cd", "drg_definition", "drg_code", "drg"])
            ms_drg = _extract_ms_drg(raw_drg)
            if not raw_ccn or not ms_drg:
                continue

            ccn = normalize_ccn(raw_ccn)
            state = str(_lookup(row, ["state", "rndrng_prvdr_state_abrvtn", "provider_state"]) or "").strip().upper()
            discharges = _to_int(_lookup(row, ["discharges", "tot_dschrgs", "total_discharges"])) or 0
            avg_covered = _to_float(_lookup(row, ["avg_covered_charges", "avg_submtd_cvrd_chrg", "average_covered_charges"]))
            avg_total = _to_float(_lookup(row, ["avg_total_payments", "avg_tot_pymt_amt", "average_total_payments"]))
            avg_medicare = _to_float(_lookup(row, ["avg_medicare_payments", "avg_mdcr_pymt_amt", "average_medicare_payments"]))

            national_discharges[ms_drg] += discharges
            if avg_medicare is not None:
                national_spend[ms_drg] += discharges * avg_medicare

            if norm_ccns and ccn not in norm_ccns:
                continue
            if norm_states and state not in norm_states:
                continue

            candidate_rows.append(
                {
                    "provider_ccn": ccn,
                    "ms_drg": ms_drg,
                    "fiscal_year": str(_lookup(row, ["fiscal_year", "fy"]) or fiscal_year).strip(),
                    "discharges": discharges,
                    "avg_covered_charges": avg_covered,
                    "avg_total_payments": avg_total,
                    "avg_medicare_payments": avg_medicare,
                    "source_dataset": source_dataset or file_path.name,
                }
            )

    top_by_vol = [
        drg for drg, _ in sorted(national_discharges.items(), key=lambda kv: (-kv[1], kv[0]))[: (top_n_national_drgs or 0)]
    ]
    top_by_spend = [
        drg for drg, _ in sorted(national_spend.items(), key=lambda kv: (-kv[1], kv[0]))[: (top_n_national_drgs or 0)]
    ]
    allowed_drgs = explicit_drgs | set(top_by_vol) | set(top_by_spend)

    filtered_rows = [
        r for r in candidate_rows if (not allowed_drgs or r["ms_drg"] in allowed_drgs)
    ]

    if filtered_rows:
        conn = get_connection(db_path)
        try:
            conn.executemany(
                """
                INSERT OR REPLACE INTO dim_medicare_provider_drg (
                    provider_ccn, ms_drg, fiscal_year, discharges,
                    avg_covered_charges, avg_total_payments, avg_medicare_payments, source_dataset
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        r["provider_ccn"],
                        r["ms_drg"],
                        r["fiscal_year"],
                        r["discharges"],
                        r["avg_covered_charges"],
                        r["avg_total_payments"],
                        r["avg_medicare_payments"],
                        r["source_dataset"],
                    )
                    for r in filtered_rows
                ],
            )
        finally:
            conn.close()

    return {
        "rows_loaded": len(filtered_rows),
        "national_top_drgs_by_volume": top_by_vol,
        "national_top_drgs_by_spend": top_by_spend,
        "allowed_drgs": sorted(allowed_drgs),
    }


def load_manifest_cohort_seed(
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    db_path: Path | str | None = None,
) -> int:
    """Seed dim_hospitals from config/hospitals_manifest.csv when full CMS info hasn't been loaded yet."""
    hospitals = read_manifest_csv(manifest_path)
    if not hospitals:
        return 0
    initialize_database(db_path)
    conn = get_connection(db_path)
    try:
        existing = {
            row[0]: row[1]
            for row in conn.execute("SELECT ccn, hospital_anon_id FROM dim_hospitals WHERE ccn IS NOT NULL").fetchall()
        }
        next_idx = len(existing) + 1
        rows = []
        for h in hospitals:
            anon_id = existing.get(h.ccn)
            if not anon_id:
                anon_id = f"HOSP_{next_idx:03d}"
                existing[h.ccn] = anon_id
                next_idx += 1
            rows.append((f"H_{h.ccn}", h.ccn, h.hospital_name, anon_id, h.city, h.state))
        conn.executemany(
            """
            INSERT INTO dim_hospitals (
                hospital_id, ccn, hospital_name, hospital_anon_id, city, state
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (ccn) DO UPDATE SET
                hospital_name = EXCLUDED.hospital_name,
                city = COALESCE(EXCLUDED.city, dim_hospitals.city),
                state = COALESCE(EXCLUDED.state, dim_hospitals.state),
                updated_at = now()
            """,
            rows,
        )
    finally:
        conn.close()
    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Load CMS reference datasets into DuckDB.")
    parser.add_argument("--db-path", type=Path, default=None, help="DuckDB database path")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH, help="Cohort manifest CSV")
    parser.add_argument("--ipps-table5", type=Path, default=None, help="CMS IPPS Table 5 CSV/TSV")
    parser.add_argument("--hospital-info", type=Path, default=None, help="CMS Hospital General Info CSV")
    parser.add_argument("--medicare-inpatient", type=Path, default=None, help="CMS Medicare Inpatient Provider DRG CSV")
    parser.add_argument("--hcris-impact", type=Path, nargs="*", default=[], help="HCRIS Cost Report and/or IPPS Impact CSV(s)")
    parser.add_argument("--filter-cohort", action="store_true", help="Filter CMS loads to states/CCNs in manifest")
    args = parser.parse_args()

    initialize_database(args.db_path)

    states: set[str] | None = None
    ccns: set[str] | None = None
    if args.filter_cohort and args.manifest.exists():
        manifest_rows = read_manifest_csv(args.manifest)
        states = {r.state for r in manifest_rows}
        ccns = {r.ccn for r in manifest_rows}

    if args.hospital_info:
        n = load_hospital_general_info(args.hospital_info, db_path=args.db_path, states=states, ccns=ccns)
        print(f"Loaded {n} rows into dim_hospitals from {args.hospital_info}")
    elif args.manifest.exists():
        n = load_manifest_cohort_seed(args.manifest, db_path=args.db_path)
        print(f"Seeded {n} cohort hospitals into dim_hospitals from {args.manifest}")

    if args.ipps_table5:
        n = load_ipps_table5(args.ipps_table5, db_path=args.db_path)
        print(f"Loaded {n} DRGs into dim_drg_reference from {args.ipps_table5}")

    for path in args.hcris_impact:
        n = load_hcris_and_impact(path, db_path=args.db_path)
        print(f"Enriched {n} hospitals in dim_hospitals from {path}")

    if args.medicare_inpatient:
        target_drgs = set(get_settings().primary_target_drgs) | {
            d.ms_drg for d in get_settings().target_drg_catalog
        }
        res = load_medicare_provider_drg(
            args.medicare_inpatient,
            db_path=args.db_path,
            states=states,
            ccns=ccns,
            target_drgs=target_drgs,
        )
        print(f"Loaded {res['rows_loaded']} Medicare provider-DRG rows from {args.medicare_inpatient}")


if __name__ == "__main__":
    main()

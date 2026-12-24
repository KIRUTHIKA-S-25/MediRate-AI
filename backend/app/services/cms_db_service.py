"""SQLite-backed CMS reference & real-data import service.

Replaces static CSV mocks with persistent SQLite tables:
  - cms_drg_weights (CMS IPPS Table 5)
  - cms_hospital_info (CMS Hospital General Information + CCN/wage/CCR context)
  - cms_medicare_inpatient (CMS Medicare Inpatient Hospitals by Provider & Service)
  - cms_sync_log (full audit trail of every import/sync)
"""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.models.database import db_session, utc_now_iso
from app.utils.config import CMS_HOSPITAL_META_PATH, CMS_IPPS_REF_PATH

STATE_TO_REGION: Dict[str, str] = {
    "CT": "Northeast", "ME": "Northeast", "MA": "Northeast", "NH": "Northeast",
    "RI": "Northeast", "VT": "Northeast", "NJ": "Northeast", "NY": "Northeast", "PA": "Northeast",
    "IL": "Midwest", "IN": "Midwest", "MI": "Midwest", "OH": "Midwest", "WI": "Midwest",
    "IA": "Midwest", "KS": "Midwest", "MN": "Midwest", "MO": "Midwest", "NE": "Midwest",
    "ND": "Midwest", "SD": "Midwest",
    "DE": "South", "FL": "South", "GA": "South", "MD": "South", "NC": "South",
    "SC": "South", "VA": "South", "DC": "South", "WV": "South", "AL": "South",
    "KY": "South", "MS": "South", "TN": "South", "AR": "South", "LA": "South",
    "OK": "South", "TX": "South",
    "AZ": "West", "CO": "West", "ID": "West", "MT": "West", "NV": "West",
    "NM": "West", "UT": "West", "WY": "West", "AK": "West", "CA": "West",
    "HI": "West", "OR": "West", "WA": "West",
}

TOP_DRG_CODES = {"064", "065", "066", "291", "292", "293", "469", "470", "871", "872"}


def normalize_hospital_name(name: str) -> str:
    """Normalize hospital name for matching uploaded MRFs against real CMS CCN records."""
    text = str(name or "").lower()
    text = re.sub(r"\[demo\]", "", text)
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\b(the|inc|llc|corp|corporation|of|and)\b", " ", text)
    text = re.sub(r"\bmedical center\b", "med ctr", text)
    text = re.sub(r"\bhospital\b", "hosp", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _col_lookup(row: Dict[str, Any], candidates: List[str]) -> Optional[Any]:
    norm_map = {re.sub(r"[^a-z0-9]+", "_", str(k).lower()).strip("_"): v for k, v in row.items()}
    for c in candidates:
        nc = re.sub(r"[^a-z0-9]+", "_", c.lower()).strip("_")
        if nc in norm_map and str(norm_map[nc]).strip() != "":
            return norm_map[nc]
    return None


def _to_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    if val is None:
        return default
    text = str(val).strip().replace("$", "").replace(",", "")
    if text.lower() in {"", "nan", "none", "null", "n/a", "not available", "*"}:
        return default
    try:
        return float(text)
    except ValueError:
        return default


def _to_int(val: Any, default: Optional[int] = None) -> Optional[int]:
    f = _to_float(val)
    return int(round(f)) if f is not None else default


def _infer_severity(desc: str) -> Tuple[str, int]:
    d = str(desc or "").upper()
    if "W/O CC/MCC" in d or "W/O MCC" in d or "WITHOUT CC/MCC" in d or "WITHOUT MCC" in d:
        return "no CC/MCC", 1
    if "W MCC" in d or "WITH MCC" in d:
        return "MCC", 3
    if "W CC" in d or "WITH CC" in d:
        return "CC", 2
    return "Standard", 1


def _log_sync(table_name: str, source_label: str, source_type: str, rows_imported: int, status: str, message: str) -> None:
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO cms_sync_log (table_name, source_label, source_type, rows_imported, status, message, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (table_name, source_label, source_type, rows_imported, status, message, utc_now_iso()),
        )


def import_drg_weights_csv(
    file_path: Path,
    source_label: str = "CMS IPPS Table 5 CSV",
    fiscal_year: str = "FY2025",
    is_reference_sample: bool = False,
    replace_samples: bool = True,
) -> Dict[str, Any]:
    """Import real CMS IPPS Table 5 MS-DRG weights CSV into SQLite cms_drg_weights."""
    now = utc_now_iso()
    records: List[tuple] = []

    with file_path.open("r", encoding="utf-8-sig", errors="replace") as f:
        reader = csv.DictReader(f)
        for row in reader:
            raw_code = _col_lookup(row, ["ms_drg", "drg", "drg_code", "ms_drg_code", "drg_cd"])
            if raw_code is None:
                continue
            code_clean = re.sub(r"[^0-9]", "", str(raw_code))
            if not code_clean:
                continue
            ms_drg = code_clean.zfill(3)

            desc = str(_col_lookup(row, ["description", "ms_drg_title", "title", "drg_desc", "drg_description"]) or f"MS-DRG {ms_drg}").strip()
            weight = _to_float(_col_lookup(row, ["drg_weight", "weights", "final_weight", "relative_weight", "relative_weighting_factor"]))
            if weight is None or weight <= 0:
                continue
            gmlos = _to_float(_col_lookup(row, ["gmlos", "geometric_mean_los", "geometric_mean_length_of_stay", "geom_los"]))
            amlos = _to_float(_col_lookup(row, ["amlos", "arithmetic_mean_los", "arithmetic_mean_length_of_stay", "arith_los"]))
            fam = str(_col_lookup(row, ["drg_family", "family"]) or "").strip() or None
            sev_level = str(_col_lookup(row, ["severity_level"]) or "").strip()
            sev_rank = _to_int(_col_lookup(row, ["severity_rank"]))
            if not sev_level or sev_rank is None:
                sev_level, sev_rank = _infer_severity(desc)

            is_top = 1 if (ms_drg in TOP_DRG_CODES or _to_int(_col_lookup(row, ["is_top_drg"]), 0) == 1) else 0
            fy = str(_col_lookup(row, ["fiscal_year", "fy"]) or fiscal_year).strip()

            records.append(
                (
                    ms_drg, fam, sev_level, sev_rank, desc, round(weight, 4),
                    round(gmlos, 2) if gmlos else None,
                    round(amlos, 2) if amlos else None,
                    is_top, fy, source_label, 1 if is_reference_sample else 0, now,
                )
            )

    if not records:
        msg = f"No valid MS-DRG weight rows found in {file_path.name}."
        _log_sync("cms_drg_weights", source_label, "csv_import", 0, "error", msg)
        raise ValueError(msg)

    with db_session() as conn:
        if not is_reference_sample and replace_samples:
            conn.execute("DELETE FROM cms_drg_weights WHERE is_reference_sample = 1")
        conn.executemany(
            """
            INSERT OR REPLACE INTO cms_drg_weights (
                ms_drg, drg_family, severity_level, severity_rank, description,
                drg_weight, gmlos, amlos, is_top_drg, fiscal_year, data_source,
                is_reference_sample, imported_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            records,
        )

    msg = f"Imported {len(records)} MS-DRG weight record(s) from '{source_label}'."
    _log_sync("cms_drg_weights", source_label, "reference_seed" if is_reference_sample else "csv_import", len(records), "ok", msg)
    return {"table": "cms_drg_weights", "rows_imported": len(records), "is_reference_sample": is_reference_sample, "message": msg}


def import_hospital_info_csv(
    file_path: Path,
    source_label: str = "CMS Hospital General Information CSV",
    is_reference_sample: bool = False,
    replace_samples: bool = True,
) -> Dict[str, Any]:
    """Import real CMS Hospital General Information CSV into SQLite cms_hospital_info."""
    now = utc_now_iso()
    records: List[tuple] = []

    with file_path.open("r", encoding="utf-8-sig", errors="replace") as f:
        reader = csv.DictReader(f)
        for idx, row in enumerate(reader, start=1):
            raw_ccn = _col_lookup(row, ["ccn", "facility_id", "provider_id", "rndrng_prvdr_ccn"])
            name = str(_col_lookup(row, ["hospital_name", "facility_name", "provider_name", "rndrng_prvdr_org_name"]) or "").strip()
            if not name:
                continue
            ccn = re.sub(r"[^A-Za-z0-9]", "", str(raw_ccn or f"UNK{idx:05d}")).zfill(6)
            state = str(_col_lookup(row, ["state", "rndrng_prvdr_state_abrvtn"]) or "").strip().upper()
            region = str(_col_lookup(row, ["region"]) or STATE_TO_REGION.get(state, "Unknown")).strip()
            city = str(_col_lookup(row, ["city", "city_town", "rndrng_prvdr_city"]) or "").strip()
            zip_code = str(_col_lookup(row, ["zip_code", "zip", "rndrng_prvdr_zip5"]) or "").strip()
            h_type = str(_col_lookup(row, ["hospital_type", "type"]) or "Acute Care Hospitals").strip()
            ownership = str(_col_lookup(row, ["ownership", "hospital_ownership"]) or "Unknown").strip()
            teaching = str(_col_lookup(row, ["teaching_status", "teaching"]) or "Unknown").strip()
            wage_idx = _to_float(_col_lookup(row, ["wage_index"]), 1.0)
            ccr = _to_float(_col_lookup(row, ["cost_to_charge_ratio", "ccr"]))
            rating = _to_int(_col_lookup(row, ["cms_rating", "hospital_overall_rating", "overall_rating"]))
            anon_id = str(_col_lookup(row, ["anon_id"]) or f"Hospital {idx:02d}").strip()

            records.append(
                (
                    ccn, name, normalize_hospital_name(name), anon_id, state, region,
                    city, zip_code, h_type, ownership, teaching, wage_idx, ccr, rating,
                    source_label, 1 if is_reference_sample else 0, now,
                )
            )

    if not records:
        msg = f"No valid hospital info rows found in {file_path.name}."
        _log_sync("cms_hospital_info", source_label, "csv_import", 0, "error", msg)
        raise ValueError(msg)

    with db_session() as conn:
        if not is_reference_sample and replace_samples:
            conn.execute("DELETE FROM cms_hospital_info WHERE is_reference_sample = 1")
        conn.executemany(
            """
            INSERT OR REPLACE INTO cms_hospital_info (
                ccn, hospital_name, normalized_name, anon_id, state, region,
                city, zip_code, hospital_type, ownership, teaching_status,
                wage_index, cost_to_charge_ratio, cms_rating, data_source,
                is_reference_sample, imported_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            records,
        )

    msg = f"Imported {len(records)} hospital record(s) into SQLite from '{source_label}'."
    _log_sync("cms_hospital_info", source_label, "reference_seed" if is_reference_sample else "csv_import", len(records), "ok", msg)
    return {"table": "cms_hospital_info", "rows_imported": len(records), "is_reference_sample": is_reference_sample, "message": msg}


def import_medicare_inpatient_csv(
    file_path: Path,
    source_label: str = "CMS Medicare Inpatient Provider & Service CSV",
    data_year: str = "2022",
    filter_states: Optional[List[str]] = None,
    filter_drgs: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Stream-import real CMS Medicare Inpatient Hospitals by Provider & Service CSV into SQLite."""
    now = utc_now_iso()
    states_set = {s.strip().upper() for s in (filter_states or []) if s.strip()}
    drgs_set = {d.strip().zfill(3) for d in (filter_drgs or []) if d.strip()}
    batch: List[tuple] = []
    imported = 0

    with db_session() as conn:
        with file_path.open("r", encoding="utf-8-sig", errors="replace") as f:
            reader = csv.DictReader(f)
            for row in reader:
                state = str(_col_lookup(row, ["rndrng_prvdr_state_abrvtn", "provider_state", "state"]) or "").strip().upper()
                if states_set and state not in states_set:
                    continue
                raw_drg = str(_col_lookup(row, ["drg_cd", "ms_drg", "drg_code", "drg_definition"]) or "")
                m = re.match(r"^\s*(\d{1,3})", raw_drg)
                if not m:
                    continue
                ms_drg = m.group(1).zfill(3)
                if drgs_set and ms_drg not in drgs_set:
                    continue

                ccn = re.sub(r"[^A-Za-z0-9]", "", str(_col_lookup(row, ["rndrng_prvdr_ccn", "ccn", "provider_id"]) or "")).zfill(6)
                name = str(_col_lookup(row, ["rndrng_prvdr_org_name", "hospital_name", "provider_name"]) or "").strip()
                if not ccn or not name:
                    continue
                desc = str(_col_lookup(row, ["drg_desc", "drg_description", "description"]) or raw_drg).strip()
                desc = re.sub(r"^\d{1,3}\s*-\s*", "", desc).strip()
                city = str(_col_lookup(row, ["rndrng_prvdr_city", "provider_city", "city"]) or "").strip()
                discharges = _to_int(_col_lookup(row, ["tot_dschrgs", "total_discharges", "discharges"]), 0)
                covered = _to_float(_col_lookup(row, ["avg_submtd_cvrd_chrg", "avg_covered_charges", "average_covered_charges"]))
                tot_pay = _to_float(_col_lookup(row, ["avg_tot_pymt_amt", "avg_total_payments", "average_total_payments"]))
                med_pay = _to_float(_col_lookup(row, ["avg_mdcr_pymt_amt", "avg_medicare_payments", "average_medicare_payments"]))
                if not tot_pay and not med_pay:
                    continue

                batch.append((ccn, name, ms_drg, desc, state, city, discharges, covered, tot_pay, med_pay, data_year, source_label, now))
                if len(batch) >= 2000:
                    conn.executemany(
                        """
                        INSERT OR REPLACE INTO cms_medicare_inpatient (
                            ccn, hospital_name, ms_drg, drg_description, state, city,
                            total_discharges, avg_covered_charges, avg_total_payments,
                            avg_medicare_payments, data_year, data_source, imported_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        batch,
                    )
                    imported += len(batch)
                    batch.clear()

            if batch:
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO cms_medicare_inpatient (
                        ccn, hospital_name, ms_drg, drg_description, state, city,
                        total_discharges, avg_covered_charges, avg_total_payments,
                        avg_medicare_payments, data_year, data_source, imported_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    batch,
                )
                imported += len(batch)

    if imported == 0:
        msg = f"No matching Medicare Inpatient rows imported from {file_path.name}."
        _log_sync("cms_medicare_inpatient", source_label, "csv_import", 0, "error", msg)
        raise ValueError(msg)

    msg = f"Imported {imported} real CMS Medicare Inpatient hospital-DRG rows from '{source_label}'."
    _log_sync("cms_medicare_inpatient", source_label, "csv_import", imported, "ok", msg)
    return {"table": "cms_medicare_inpatient", "rows_imported": imported, "message": msg}


def seed_cms_reference_tables_if_empty() -> None:
    """Populate SQLite CMS reference tables from bundled snapshot CSVs only if empty."""
    with db_session() as conn:
        drg_cnt = int(conn.execute("SELECT COUNT(*) AS c FROM cms_drg_weights").fetchone()["c"])
        hosp_cnt = int(conn.execute("SELECT COUNT(*) AS c FROM cms_hospital_info").fetchone()["c"])

    if drg_cnt == 0 and CMS_IPPS_REF_PATH.exists():
        import_drg_weights_csv(
            CMS_IPPS_REF_PATH,
            source_label="Bundled IPPS Reference Snapshot (cms_ipps_reference.csv)",
            fiscal_year="FY2025",
            is_reference_sample=True,
            replace_samples=False,
        )
    if hosp_cnt == 0 and CMS_HOSPITAL_META_PATH.exists():
        import_hospital_info_csv(
            CMS_HOSPITAL_META_PATH,
            source_label="Bundled Hospital Metadata Snapshot (cms_hospital_metadata.csv)",
            is_reference_sample=True,
            replace_samples=False,
        )


def sync_cms_from_url(table_name: str, url: str, data_year: str = "FY2025") -> Dict[str, Any]:
    """Attempt live HTTP download of a public CMS CSV/JSON file into SQLite (respects WAF/403 cleanly)."""
    import tempfile, os

    try:
        with httpx.Client(timeout=30.0, follow_redirects=True, headers={"User-Agent": "MediRate-AI/2.0"}) as client:
            resp = client.get(url)
            if resp.status_code != 200:
                msg = (
                    f"Remote CMS source returned HTTP {resp.status_code}. "
                    "If blocked by CMS network policy/WAF from this environment, download the CSV manually "
                    "in your browser and import it via the CMS Database page."
                )
                _log_sync(table_name, url, "online_sync", 0, "blocked", msg)
                raise RuntimeError(msg)
            content = resp.content
    except httpx.HTTPError as exc:
        msg = f"Network error reaching {url}: {exc}"
        _log_sync(table_name, url, "online_sync", 0, "error", msg)
        raise RuntimeError(msg) from exc

    with tempfile.NamedTemporaryFile(delete=False, suffix=".csv") as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)

    try:
        if table_name == "cms_drg_weights":
            return import_drg_weights_csv(tmp_path, source_label=url, fiscal_year=data_year, is_reference_sample=False)
        if table_name == "cms_hospital_info":
            return import_hospital_info_csv(tmp_path, source_label=url, is_reference_sample=False)
        if table_name == "cms_medicare_inpatient":
            return import_medicare_inpatient_csv(tmp_path, source_label=url, data_year=data_year)
        raise ValueError(f"Unsupported CMS table: {table_name}")
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def get_cms_db_status() -> Dict[str, Any]:
    """Return live SQLite CMS table counts, real vs bundled breakdown, and recent sync logs."""
    with db_session() as conn:
        drg_total = int(conn.execute("SELECT COUNT(*) AS c FROM cms_drg_weights").fetchone()["c"])
        drg_real = int(conn.execute("SELECT COUNT(*) AS c FROM cms_drg_weights WHERE is_reference_sample = 0").fetchone()["c"])
        hosp_total = int(conn.execute("SELECT COUNT(*) AS c FROM cms_hospital_info").fetchone()["c"])
        hosp_real = int(conn.execute("SELECT COUNT(*) AS c FROM cms_hospital_info WHERE is_reference_sample = 0").fetchone()["c"])
        inpat_total = int(conn.execute("SELECT COUNT(*) AS c FROM cms_medicare_inpatient").fetchone()["c"])
        inpat_hospitals = int(conn.execute("SELECT COUNT(DISTINCT ccn) AS c FROM cms_medicare_inpatient").fetchone()["c"])
        inpat_drgs = int(conn.execute("SELECT COUNT(DISTINCT ms_drg) AS c FROM cms_medicare_inpatient").fetchone()["c"])
        states = [r["state"] for r in conn.execute("SELECT DISTINCT state FROM cms_hospital_info WHERE state IS NOT NULL ORDER BY state").fetchall()]
        logs = [dict(r) for r in conn.execute("SELECT * FROM cms_sync_log ORDER BY id DESC LIMIT 12").fetchall()]

    return {
        "tables": {
            "cms_drg_weights": {
                "total_rows": drg_total,
                "real_rows": drg_real,
                "reference_sample_rows": drg_total - drg_real,
                "using_real_data": drg_real > 0,
            },
            "cms_hospital_info": {
                "total_rows": hosp_total,
                "real_rows": hosp_real,
                "reference_sample_rows": hosp_total - hosp_real,
                "using_real_data": hosp_real > 0,
                "states": states,
            },
            "cms_medicare_inpatient": {
                "total_rows": inpat_total,
                "distinct_hospitals": inpat_hospitals,
                "distinct_drgs": inpat_drgs,
                "using_real_data": inpat_total > 0,
            },
        },
        "sync_log": logs,
    }


def export_medicare_inpatient_to_temp_csv(
    states: Optional[List[str]] = None,
    drg_codes: Optional[List[str]] = None,
) -> Tuple[Path, int]:
    """Export real SQLite cms_medicare_inpatient rows into a temporary MRF-compatible CSV."""
    import tempfile

    where = ["1=1"]
    params: List[Any] = []
    if states:
        s_clean = [s.strip().upper() for s in states if s.strip()]
        if s_clean:
            where.append(f"state IN ({','.join('?' * len(s_clean))})")
            params.extend(s_clean)
    if drg_codes:
        d_clean = [d.strip().zfill(3) for d in drg_codes if d.strip()]
        if d_clean:
            where.append(f"ms_drg IN ({','.join('?' * len(d_clean))})")
            params.extend(d_clean)

    with db_session() as conn:
        rows = conn.execute(
            f"""
            SELECT ccn, hospital_name, state, ms_drg, drg_description, avg_covered_charges,
                   avg_total_payments, avg_medicare_payments, total_discharges, data_year
            FROM cms_medicare_inpatient
            WHERE {' AND '.join(where)}
            ORDER BY ms_drg, hospital_name
            """,
            params,
        ).fetchall()

    if not rows:
        raise ValueError(
            "No real CMS Medicare Inpatient records found in SQLite. "
            "Import a CMS Inpatient Provider & Service CSV first via the CMS Database page."
        )

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".csv", mode="w", newline="", encoding="utf-8")
    writer = csv.writer(tmp)
    writer.writerow([
        "ccn", "state", "hospital_name", "procedure_code", "code_type", "procedure_name", "payer_name",
        "negotiated_rate", "methodology", "gross_charge", "median_allowed_amount",
        "claim_count", "billing_class", "service_setting", "currency", "service_date", "schema_version",
    ])
    for r in rows:
        writer.writerow([
            r["ccn"], r["state"], r["hospital_name"], r["ms_drg"], "MS-DRG", r["drg_description"] or f"MS-DRG {r['ms_drg']}",
            "Medicare (CMS Official)", r["avg_total_payments"] or r["avg_medicare_payments"],
            "case_rate", r["avg_covered_charges"] or "", r["avg_medicare_payments"] or "",
            r["total_discharges"] or "", "inpatient", "inpatient", "USD",
            f"{r['data_year']}-01-01" if r["data_year"] else "", "cms_inpatient_provider_service",
        ])
    tmp.close()
    return Path(tmp.name), len(rows)

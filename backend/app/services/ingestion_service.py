"""Streaming & chunked ingestion service supporting CSV, JSON, CMS MRF nested JSON, and multi-GB local files."""

from __future__ import annotations

from decimal import Decimal
import json
import os
import tempfile
import re
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import numpy as np
import pandas as pd

from app.models.database import db_session, utc_now_iso
from app.utils.column_mapper import detect_cms_schema_version, infer_column_mapping
from app.utils.config import ALLOWED_EXTENSIONS, CSV_STREAM_CHUNK_SIZE, MAX_UPLOAD_BYTES


class IngestionError(ValueError):
    """Raised when an uploaded or local file cannot be parsed or validated."""


def _clean_for_json(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, Decimal):
        return float(val)
    if isinstance(val, (float, np.floating)):
        if np.isnan(val) or np.isinf(val):
            return None
        return float(val)
    if isinstance(val, (np.integer,)):
        return int(val)
    if isinstance(val, (np.bool_,)):
        return bool(val)
    if isinstance(val, dict):
        return {str(k): _clean_for_json(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_clean_for_json(v) for v in val]
    return val


def _flatten_cms_mrf(payload: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """Flatten a simplified CMS-style nested MRF JSON object (including 2026 allowed-amount fields)."""
    items = payload.get("standard_charge_information")
    if not isinstance(items, list):
        return None

    hospital_name = (
        payload.get("hospital_name")
        or payload.get("reporting_entity_name")
        or payload.get("facility_name")
        or ""
    )
    last_updated = payload.get("last_updated_on") or payload.get("effective_date") or ""
    schema_ver = payload.get("version") or "cms_v2_json"
    rows: List[Dict[str, Any]] = []

    for item in items:
        if not isinstance(item, dict):
            continue
        desc = item.get("description") or item.get("procedure_name") or ""
        codes = item.get("code_information") or []
        proc_code = ""
        code_type = ""
        if isinstance(codes, list) and codes:
            proc_code = str(codes[0].get("code", ""))
            code_type = str(codes[0].get("type", ""))
        elif item.get("procedure_code"):
            proc_code = str(item["procedure_code"])

        charges = item.get("standard_charges") or []
        for ch in charges:
            if not isinstance(ch, dict):
                continue
            setting = ch.get("setting") or ch.get("service_setting") or ""
            gross = ch.get("gross_charge")
            cash = ch.get("discounted_cash") or ch.get("discounted_cash_price")
            payers_info = ch.get("payers_information") or []
            if isinstance(payers_info, list) and payers_info:
                for p in payers_info:
                    if not isinstance(p, dict):
                        continue
                    rate = p.get("standard_charge_dollar")
                    methodology = p.get("methodology") or ch.get("methodology") or ""
                    if rate is None and p.get("standard_charge_percentage") is not None:
                        rate = p.get("standard_charge_percentage")
                        methodology = methodology or "percent_of_charges"
                    if rate is None:
                        rate = p.get("negotiated_rate")

                    rows.append(
                        {
                            "hospital_name": hospital_name,
                            "procedure_code": proc_code,
                            "code_type": code_type,
                            "procedure_name": desc,
                            "payer_name": p.get("payer_name", ""),
                            "negotiated_rate": rate,
                            "methodology": methodology,
                            "gross_charge": gross,
                            "discounted_cash_price": cash,
                            "median_allowed_amount": p.get("median_amount") or p.get("median_allowed_amount"),
                            "allowed_p10": p.get("10th_percentile") or p.get("allowed_p10"),
                            "allowed_p90": p.get("90th_percentile") or p.get("allowed_p90"),
                            "claim_count": p.get("count") or p.get("claim_count"),
                            "billing_class": p.get("billing_class", ch.get("billing_class", "")),
                            "service_setting": setting,
                            "currency": p.get("currency", ch.get("currency", "USD")),
                            "service_date": p.get("effective_date", last_updated),
                            "schema_version": schema_ver,
                        }
                    )
            else:
                rows.append(
                    {
                        "hospital_name": hospital_name,
                        "procedure_code": proc_code,
                        "code_type": code_type,
                        "procedure_name": desc,
                        "payer_name": ch.get("payer_name", ""),
                        "negotiated_rate": ch.get("negotiated_rate"),
                        "methodology": ch.get("methodology", ""),
                        "gross_charge": gross,
                        "discounted_cash_price": cash,
                        "billing_class": ch.get("billing_class", ""),
                        "service_setting": setting,
                        "currency": ch.get("currency", "USD"),
                        "service_date": ch.get("effective_date", last_updated),
                        "schema_version": schema_ver,
                    }
                )
    return rows


def _flatten_single_cms_item(
    item: Dict[str, Any],
    hospital_name: str,
    last_updated: str,
    schema_ver: str,
) -> List[Dict[str, Any]]:
    """Flatten one CMS `standard_charge_information` item into canonical tall rows."""
    out: List[Dict[str, Any]] = []
    if not isinstance(item, dict):
        return out
    desc = item.get("description") or item.get("procedure_name") or ""
    codes = item.get("code_information") or []
    proc_code = ""
    code_type = ""
    if isinstance(codes, list) and codes:
        proc_code = str(codes[0].get("code", ""))
        code_type = str(codes[0].get("type", ""))
    elif item.get("procedure_code"):
        proc_code = str(item["procedure_code"])

    for ch in item.get("standard_charges") or []:
        if not isinstance(ch, dict):
            continue
        setting = ch.get("setting") or ch.get("service_setting") or ""
        gross = ch.get("gross_charge")
        cash = ch.get("discounted_cash") or ch.get("discounted_cash_price")
        payers_info = ch.get("payers_information") or []
        if isinstance(payers_info, list) and payers_info:
            for p in payers_info:
                if not isinstance(p, dict):
                    continue
                rate = p.get("standard_charge_dollar")
                methodology = p.get("methodology") or ch.get("methodology") or ""
                if rate is None and p.get("standard_charge_percentage") is not None:
                    rate = p.get("standard_charge_percentage")
                    methodology = methodology or "percent_of_charges"
                if rate is None:
                    rate = p.get("negotiated_rate")
                out.append(
                    {
                        "hospital_name": hospital_name,
                        "procedure_code": proc_code,
                        "code_type": code_type,
                        "procedure_name": desc,
                        "payer_name": p.get("payer_name", ""),
                        "negotiated_rate": rate,
                        "methodology": methodology,
                        "gross_charge": gross,
                        "discounted_cash_price": cash,
                        "median_allowed_amount": p.get("median_amount") or p.get("median_allowed_amount"),
                        "allowed_p10": p.get("10th_percentile") or p.get("allowed_p10"),
                        "allowed_p90": p.get("90th_percentile") or p.get("allowed_p90"),
                        "claim_count": p.get("count") or p.get("claim_count"),
                        "billing_class": p.get("billing_class", ch.get("billing_class", "")),
                        "service_setting": setting,
                        "currency": p.get("currency", ch.get("currency", "USD")),
                        "service_date": p.get("effective_date", last_updated),
                        "schema_version": schema_ver,
                    }
                )
        else:
            out.append(
                {
                    "hospital_name": hospital_name,
                    "procedure_code": proc_code,
                    "code_type": code_type,
                    "procedure_name": desc,
                    "payer_name": ch.get("payer_name", ""),
                    "negotiated_rate": ch.get("negotiated_rate"),
                    "methodology": ch.get("methodology", ""),
                    "gross_charge": gross,
                    "discounted_cash_price": cash,
                    "billing_class": ch.get("billing_class", ""),
                    "service_setting": setting,
                    "currency": ch.get("currency", "USD"),
                    "service_date": ch.get("effective_date", last_updated),
                    "schema_version": schema_ver,
                }
            )
    return out


def _detect_wide_cms_csv_payers(columns: List[str]) -> Dict[Tuple[str, str], Dict[str, str]]:
    """
    Detect CMS wide-format multi-payer CSV headers such as:
      standard_charge|BlueCross|PPO|negotiated_dollar
      standard_charge|BlueCross|PPO|negotiated_percentage
      standard_charge|BlueCross|PPO|methodology
      standard_charge|BlueCross|PPO|median_amount
      standard_charge|BlueCross|PPO|10th_percentile
      standard_charge|BlueCross|PPO|90th_percentile
      standard_charge|BlueCross|PPO|count
    """
    groups: Dict[Tuple[str, str], Dict[str, str]] = {}
    pat = re.compile(
        r"^standard_charge\|([^|]+)\|([^|]+)\|(negotiated_dollar|negotiated_percentage|methodology|median_amount|10th_percentile|90th_percentile|count|estimated_amount)$",
        flags=re.IGNORECASE,
    )
    for col in columns:
        m = pat.match(str(col).strip())
        if not m:
            continue
        payer, plan, metric = m.group(1).strip(), m.group(2).strip(), m.group(3).lower()
        groups.setdefault((payer, plan), {})[metric] = col
    return groups


def _unpivot_wide_csv_chunk(
    chunk_df: pd.DataFrame,
    payer_groups: Dict[Tuple[str, str], Dict[str, str]],
    default_hospital_name: str,
) -> pd.DataFrame:
    """Unpivot one chunk of a CMS wide-format CSV into canonical tall rows."""
    cols_lower = {c.lower().strip(): c for c in chunk_df.columns}

    def pick(row: Dict[str, Any], names: List[str], default: Any = "") -> Any:
        for n in names:
            actual = cols_lower.get(n)
            if actual and row.get(actual) not in (None, ""):
                return row.get(actual)
        return default

    tall_rows: List[Dict[str, Any]] = []
    for row in chunk_df.to_dict(orient="records"):
        hospital = str(pick(row, ["hospital_name", "facility_name", "provider_name"], default_hospital_name)).strip()
        proc_code = pick(row, ["code|1", "code_1", "ms_drg", "procedure_code", "billing_code"], "")
        code_type = pick(row, ["code|1|type", "code_1_type", "code_type", "billing_code_type"], "")
        proc_name = pick(row, ["description", "procedure_name"], "")
        setting = pick(row, ["setting", "service_setting"], "inpatient")
        billing_class = pick(row, ["billing_class"], setting)
        gross = pick(row, ["standard_charge|gross", "gross_charge"], "")
        cash = pick(row, ["standard_charge|discounted_cash", "discounted_cash_price"], "")
        svc_date = pick(row, ["last_updated_on", "effective_date", "service_date"], "")

        for (payer, plan), metric_cols in payer_groups.items():
            dollar_col = metric_cols.get("negotiated_dollar")
            pct_col = metric_cols.get("negotiated_percentage")
            est_col = metric_cols.get("estimated_amount")
            meth_col = metric_cols.get("methodology")
            med_col = metric_cols.get("median_amount")
            p10_col = metric_cols.get("10th_percentile")
            p90_col = metric_cols.get("90th_percentile")
            cnt_col = metric_cols.get("count")

            rate = row.get(dollar_col, "") if dollar_col else ""
            methodology = str(row.get(meth_col, "") if meth_col else "").strip()
            if str(rate).strip() == "" and pct_col and str(row.get(pct_col, "")).strip() != "":
                rate = row.get(pct_col, "")
                methodology = methodology or "percent_of_charges"
            if str(rate).strip() == "" and est_col and str(row.get(est_col, "")).strip() != "":
                rate = row.get(est_col, "")
            if str(rate).strip() == "":
                continue

            tall_rows.append(
                {
                    "hospital_name": hospital,
                    "procedure_code": proc_code,
                    "code_type": code_type,
                    "procedure_name": proc_name,
                    "payer_name": f"{payer} ({plan})" if plan and plan.lower() != payer.lower() else payer,
                    "negotiated_rate": rate,
                    "methodology": methodology or "case_rate",
                    "gross_charge": gross,
                    "discounted_cash_price": cash,
                    "median_allowed_amount": row.get(med_col, "") if med_col else "",
                    "allowed_p10": row.get(p10_col, "") if p10_col else "",
                    "allowed_p90": row.get(p90_col, "") if p90_col else "",
                    "claim_count": row.get(cnt_col, "") if cnt_col else "",
                    "billing_class": billing_class,
                    "service_setting": setting,
                    "currency": "USD",
                    "service_date": svc_date,
                    "schema_version": "cms_v2_wide_unpivoted",
                }
            )
    return pd.DataFrame(tall_rows) if tall_rows else pd.DataFrame()


def _iter_csv_chunks(
    file_path: Path,
    chunk_size: int,
    fallback_hospital_name: str,
) -> Tuple[Iterator[pd.DataFrame], List[str], bool]:
    """Return a streaming DataFrame chunk iterator, auto-unpivoting CMS wide CSVs chunk by chunk."""
    encoding = "utf-8-sig"
    try:
        with file_path.open("r", encoding="utf-8-sig") as f:
            f.read(2048)
    except UnicodeDecodeError:
        encoding = "latin-1"

    try:
        header_df = pd.read_csv(file_path, nrows=0, encoding=encoding)
        raw_cols = [str(c).strip() for c in header_df.columns]
    except Exception as exc:
        raise IngestionError(f"Invalid CSV structure: {exc}") from exc

    wide_groups = _detect_wide_cms_csv_payers(raw_cols)
    warnings: List[str] = [f"File decoded using {encoding}."] if encoding != "utf-8-sig" else []

    try:
        reader = pd.read_csv(
            file_path,
            dtype=str,
            keep_default_na=False,
            chunksize=chunk_size,
            encoding=encoding,
        )
    except Exception as exc:
        raise IngestionError(f"Invalid CSV structure: {exc}") from exc

    if not wide_groups:
        return reader, warnings, False

    warnings.append(
        f"Detected CMS wide-format multi-payer CSV ({len(wide_groups)} payer/plan column groups). "
        "Unpivoted into canonical tall rows during streaming ingestion."
    )

    def _gen_unpivoted() -> Iterator[pd.DataFrame]:
        for chunk_df in reader:
            chunk_df.columns = [str(c).strip() for c in chunk_df.columns]
            tall_df = _unpivot_wide_csv_chunk(chunk_df, wide_groups, fallback_hospital_name)
            if not tall_df.empty:
                yield tall_df

    return _gen_unpivoted(), warnings, True


def _iter_json_records(file_path: Path, chunk_size: int = 5000) -> Tuple[Iterator[List[Dict[str, Any]]], List[str]]:
    """
    Stream JSON records via `ijson` when installed for BOTH:
      - Top-level JSON arrays (`[...]`)
      - Multi-GB CMS nested MRF JSON objects (`{"standard_charge_information": [...]}`)
    Falls back cleanly to standard json.load() if `ijson` is unavailable or non-CMS dict.
    """
    warnings: List[str] = []
    try:
        import ijson  # type: ignore

        with file_path.open("rb") as f:
            head = f.read(1024).lstrip()

        if head.startswith(b"["):
            def _gen_array() -> Iterator[List[Dict[str, Any]]]:
                batch: List[Dict[str, Any]] = []
                with file_path.open("rb") as f:
                    for obj in ijson.items(f, "item", use_float=True):
                        if isinstance(obj, dict):
                            batch.append(obj)
                        if len(batch) >= chunk_size:
                            yield batch
                            batch = []
                if batch:
                    yield batch

            warnings.append("Streamed top-level JSON array via ijson.")
            return _gen_array(), warnings

        # Check if it's a CMS nested object containing `standard_charge_information`
        if head.startswith(b"{"):
            hosp_name = ""
            last_upd = ""
            schema_ver = "cms_v3_2026_json_streamed"
            has_cms_items = False
            with file_path.open("rb") as f:
                for prefix, event, value in ijson.parse(f):
                    if prefix in ("hospital_name", "reporting_entity_name", "facility_name") and event == "string":
                        hosp_name = str(value)
                    elif prefix in ("last_updated_on", "effective_date") and event == "string":
                        last_upd = str(value)
                    elif prefix == "version" and event == "string":
                        schema_ver = str(value)
                    elif prefix == "standard_charge_information" and event == "start_array":
                        has_cms_items = True
                        break

            if has_cms_items:
                def _gen_nested_cms() -> Iterator[List[Dict[str, Any]]]:
                    batch: List[Dict[str, Any]] = []
                    with file_path.open("rb") as f:
                        for item in ijson.items(f, "standard_charge_information.item", use_float=True):
                            rows = _flatten_single_cms_item(item, hosp_name, last_upd, schema_ver)
                            batch.extend(rows)
                            if len(batch) >= chunk_size:
                                yield batch
                                batch = []
                    if batch:
                        yield batch

                warnings.append("Streamed nested CMS MRF JSON (`standard_charge_information.item`) via ijson.")
                return _gen_nested_cms(), warnings
    except ImportError:
        warnings.append("ijson not installed; using in-memory JSON parser (install `ijson` for multi-GB JSON streaming).")
    except Exception:
        pass

    try:
        with file_path.open("r", encoding="utf-8-sig") as f:
            payload = json.load(f)
    except Exception as exc:
        raise IngestionError(f"Invalid JSON file: {exc}") from exc

    records: Optional[List[Dict[str, Any]]] = None
    if isinstance(payload, list):
        records = payload
    elif isinstance(payload, dict):
        cms_rows = _flatten_cms_mrf(payload)
        if cms_rows is not None:
            records = cms_rows
            warnings.append("Detected CMS-style nested MRF JSON and flattened records.")
        else:
            for key in ("records", "data", "items", "prices", "rates"):
                if isinstance(payload.get(key), list):
                    records = payload[key]
                    break
            if records is None and payload:
                records = [payload]

    if not records or not isinstance(records, list):
        raise IngestionError("JSON must contain a non-empty array of pricing records.")
    if any(not isinstance(r, dict) for r in records):
        raise IngestionError("Every record in the JSON array must be an object/dictionary.")

    def _gen_batches() -> Iterator[List[Dict[str, Any]]]:
        for i in range(0, len(records), chunk_size):
            yield records[i : i + chunk_size]

    return _gen_batches(), warnings


def ingest_from_path(
    file_path: Path,
    filename: str,
    is_synthetic: bool = False,
    notes: Optional[str] = None,
    user_mapping: Optional[Dict[str, str]] = None,
    filter_codes: Optional[List[str]] = None,
    chunk_size: int = CSV_STREAM_CHUNK_SIZE,
) -> Dict[str, Any]:
    """
    Stream CSV or JSON records from disk directly into SQLite in bounded-memory chunks.
    Supports optional DRG/procedure code filtering during ingestion so multi-GB MRFs
    can be parsed on a laptop for top DRGs only.
    """
    if not file_path.exists():
        raise IngestionError(f"File not found: {file_path}")
    file_size = file_path.stat().st_size
    if file_size == 0:
        raise IngestionError("Uploaded file is empty.")

    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise IngestionError(
            f"Unsupported file format '{ext or 'unknown'}'. Please upload a .csv or .json file."
        )

    code_filter_set = {c.strip().upper().lstrip("0") or "0" for c in (filter_codes or []) if c.strip()}
    file_type = "csv" if ext == ".csv" else "json"
    source_columns: List[str] = []
    preview_rows: List[Dict[str, Any]] = []
    warnings: List[str] = []
    total_rows = 0
    mapping: Dict[str, str] = {}
    missing_required: List[str] = []
    unmapped_columns: List[str] = []
    schema_version = "generic"

    now = utc_now_iso()
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO datasets (
                filename, file_type, status, is_synthetic, uploaded_at, raw_row_count, notes
            ) VALUES (?, ?, 'uploading', ?, ?, 0, ?)
            """,
            (filename, file_type, 1 if is_synthetic else 0, now, notes),
        )
        dataset_id = int(cur.lastrowid)

        try:
            if file_type == "csv":
                fallback_hosp = Path(filename).stem.replace("_", " ").title()
                chunks, csv_warns, was_wide = _iter_csv_chunks(file_path, chunk_size, fallback_hosp)
                warnings.extend(csv_warns)
                row_idx = 0
                for chunk_df in chunks:
                    chunk_df.columns = [str(c).strip() for c in chunk_df.columns]
                    if not source_columns:
                        source_columns = list(chunk_df.columns)
                        mapping, missing_required, unmapped_columns = infer_column_mapping(
                            source_columns, user_mapping
                        )
                    code_col = mapping.get("procedure_code")
                    batch_params: List[Tuple[int, int, str]] = []
                    for rec in chunk_df.to_dict(orient="records"):
                        clean = {str(k): _clean_for_json(v) for k, v in rec.items()}
                        if code_filter_set and code_col:
                            c_val = str(clean.get(code_col) or "").strip().upper().lstrip("0") or "0"
                            if c_val not in code_filter_set:
                                continue
                        if len(preview_rows) < 20:
                            preview_rows.append(clean)
                        batch_params.append((dataset_id, row_idx, json.dumps(clean)))
                        row_idx += 1
                    if batch_params:
                        conn.executemany(
                            "INSERT INTO raw_records (dataset_id, row_index, raw_json) VALUES (?, ?, ?)",
                            batch_params,
                        )
                total_rows = row_idx
            else:
                batches, json_warns = _iter_json_records(file_path, chunk_size=min(chunk_size, 5000))
                warnings.extend(json_warns)
                row_idx = 0
                for batch in batches:
                    if not source_columns and batch:
                        source_columns = [str(k).strip() for k in batch[0].keys()]
                        mapping, missing_required, unmapped_columns = infer_column_mapping(
                            source_columns, user_mapping
                        )
                    code_col = mapping.get("procedure_code")
                    batch_params = []
                    for rec in batch:
                        clean = {str(k).strip(): _clean_for_json(v) for k, v in rec.items()}
                        if code_filter_set and code_col:
                            c_val = str(clean.get(code_col) or "").strip().upper().lstrip("0") or "0"
                            if c_val not in code_filter_set:
                                continue
                        if len(preview_rows) < 20:
                            preview_rows.append(clean)
                        batch_params.append((dataset_id, row_idx, json.dumps(clean)))
                        row_idx += 1
                    if batch_params:
                        conn.executemany(
                            "INSERT INTO raw_records (dataset_id, row_index, raw_json) VALUES (?, ?, ?)",
                            batch_params,
                        )
                total_rows = row_idx

            if total_rows == 0:
                raise IngestionError(
                    "File contains no matching data rows."
                    if code_filter_set
                    else f"{file_type.upper()} file contains no data rows."
                )

            schema_version = detect_cms_schema_version(source_columns, file_type, preview_rows)
            if code_filter_set:
                warnings.append(
                    f"Filtered during streaming ingestion to {len(code_filter_set)} target code(s)."
                )
            if missing_required:
                warnings.append(
                    "Missing required canonical fields: "
                    + ", ".join(missing_required)
                    + ". Preprocessing requires these columns to be mapped."
                )
            if unmapped_columns:
                warnings.append(
                    f"{len(unmapped_columns)} extra source column(s) preserved in raw storage: "
                    + ", ".join(unmapped_columns[:6])
                )

            conn.execute(
                """
                UPDATE datasets
                SET status = 'uploaded',
                    raw_row_count = ?,
                    column_mapping_json = ?,
                    source_columns_json = ?,
                    unmapped_columns_json = ?,
                    schema_version = ?
                WHERE id = ?
                """,
                (
                    total_rows,
                    json.dumps(mapping),
                    json.dumps(source_columns),
                    json.dumps(unmapped_columns),
                    schema_version,
                    dataset_id,
                ),
            )
        except Exception:
            conn.execute("DELETE FROM datasets WHERE id = ?", (dataset_id,))
            raise

    message = (
        f"Stream-ingested {total_rows} raw records from '{filename}' (schema: {schema_version})."
        if not missing_required
        else f"Uploaded {total_rows} raw records, but required field(s) are missing: {', '.join(missing_required)}."
    )

    return {
        "dataset_id": dataset_id,
        "filename": filename,
        "file_type": file_type,
        "schema_version": schema_version,
        "is_synthetic": is_synthetic,
        "raw_row_count": total_rows,
        "source_columns": source_columns,
        "column_mapping": mapping,
        "missing_required_fields": missing_required,
        "unmapped_columns": unmapped_columns,
        "preview_rows": preview_rows,
        "warnings": warnings,
        "message": message,
    }


def ingest_upload(
    filename: str,
    content: bytes,
    is_synthetic: bool = False,
    notes: Optional[str] = None,
    user_mapping: Optional[Dict[str, str]] = None,
    filter_codes: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Write uploaded bytes to a temporary file and stream-parse it via ingest_from_path."""
    if not content or len(content) == 0:
        raise IngestionError("Uploaded file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise IngestionError(
            f"File exceeds maximum allowed size of {MAX_UPLOAD_BYTES // (1024 * 1024)} MB. "
            "Use POST /api/ingest-local to stream multi-GB files directly from disk."
        )

    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise IngestionError(
            f"Unsupported file format '{ext or 'unknown'}'. Please upload a .csv or .json file."
        )

    with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)

    try:
        return ingest_from_path(
            file_path=tmp_path,
            filename=filename,
            is_synthetic=is_synthetic,
            notes=notes,
            user_mapping=user_mapping,
            filter_codes=filter_codes,
        )
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass

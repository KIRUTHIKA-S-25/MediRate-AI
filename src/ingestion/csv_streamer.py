"""Memory-bounded streaming CSV MRF parser supporting CMS v2+ metadata headers, tall & wide layouts."""

from __future__ import annotations

import argparse
import csv
import logging
import re
import time
from pathlib import Path
from typing import Any

from config.settings import get_settings
from src.acquisition.curate_cohort import normalize_ccn
from src.ingestion.common import (
    ParquetBatchWriter,
    extract_drg_code,
    get_peak_rss_mb,
    is_drg_record,
    normalize_rate_type,
    normalize_setting,
    to_float,
    to_int,
)
from src.ingestion.models import IngestionDiagnostics, RawMRFRow

logger = logging.getLogger(__name__)

WIDE_4PART_PATTERN = re.compile(
    r"^standard_charge\|([^|]+)\|([^|]+)\|(negotiated_dollar|negotiated_percentage|negotiated_algorithm|methodology|estimated_amount|median_amount|10th_percentile|90th_percentile|count)$",
    re.IGNORECASE,
)
WIDE_3PART_PATTERN = re.compile(
    r"^standard_charge\|([^|]+)\|(negotiated_dollar|negotiated_percentage|negotiated_algorithm|methodology|estimated_amount|median_amount|10th_percentile|90th_percentile|count)$",
    re.IGNORECASE,
)
WIDE_NOTES_PATTERN = re.compile(
    r"^additional_payer_notes\|([^|]+)(?:\|([^|]+))?$",
    re.IGNORECASE,
)

CODE_SLOT_PATTERN = re.compile(r"^code\|(\d+)$", re.IGNORECASE)


def _norm_col(name: str) -> str:
    return re.sub(r"[^a-z0-9|]+", "_", str(name or "").strip().lower()).strip("_")


def _looks_like_charge_header(row: list[str]) -> bool:
    """Return True if a CSV row looks like the actual data column header rather than metadata."""
    lowered = {c.strip().lower() for c in row if c.strip()}
    has_code_col = any(
        c in lowered
        for c in (
            "code|1",
            "billing_code",
            "procedure_code",
            "ms_drg",
            "drg_code",
            "code",
        )
    )
    has_charge_col = any(
        c.startswith("standard_charge|")
        or c in ("negotiated_rate", "negotiated_dollar", "gross_charge", "description")
        for c in lowered
    )
    return has_code_col and has_charge_col


def _looks_like_cms_metadata_banner(row: list[str]) -> bool:
    lowered = {c.strip().lower() for c in row if c.strip()}
    return any(
        k in lowered
        for k in ("hospital_name", "last_updated_on", "hospital_location", "hospital_address", "version")
    ) and not _looks_like_charge_header(row)


def _detect_header_and_metadata(
    reader: Any,
) -> tuple[list[str], dict[str, str]]:
    """Auto-detect CMS v2.0 2-row metadata banner vs. standard row-1 header."""
    meta: dict[str, str] = {}
    buffered_rows: list[list[str]] = []

    for row in reader:
        if not any(cell.strip() for cell in row):
            continue
        buffered_rows.append(row)
        if _looks_like_charge_header(row):
            # If preceded by 2-row metadata header (keys + values), parse them
            if len(buffered_rows) >= 3 and _looks_like_cms_metadata_banner(buffered_rows[0]):
                meta_keys = [k.strip().lower() for k in buffered_rows[0]]
                meta_vals = buffered_rows[1]
                for idx, key in enumerate(meta_keys):
                    if key and idx < len(meta_vals) and meta_vals[idx].strip():
                        meta[key] = meta_vals[idx].strip()
            return [c.strip() for c in row], meta
        if len(buffered_rows) >= 6:
            break

    if buffered_rows:
        return [c.strip() for c in buffered_rows[0]], meta
    raise ValueError("Empty CSV file; no header row found.")


def _detect_wide_payer_groups(
    columns: list[str],
) -> tuple[dict[tuple[str, str], dict[str, int]], dict[tuple[str, str], int]]:
    """Map (payer_name, plan_name) -> {metric_name: col_idx} and notes column indices."""
    groups: dict[tuple[str, str], dict[str, int]] = {}
    notes_cols: dict[tuple[str, str], int] = {}

    for idx, col in enumerate(columns):
        col_clean = col.strip()
        m4 = WIDE_4PART_PATTERN.match(col_clean)
        if m4:
            payer, plan, metric = m4.group(1).strip(), m4.group(2).strip(), m4.group(3).lower()
            groups.setdefault((payer, plan), {})[metric] = idx
            continue
        m3 = WIDE_3PART_PATTERN.match(col_clean)
        if m3:
            payer, metric = m3.group(1).strip(), m3.group(2).lower()
            groups.setdefault((payer, ""), {})[metric] = idx
            continue
        mn = WIDE_NOTES_PATTERN.match(col_clean)
        if mn:
            payer = mn.group(1).strip()
            plan = (mn.group(2) or "").strip()
            notes_cols[(payer, plan)] = idx

    return groups, notes_cols


def _build_column_index(columns: list[str]) -> dict[str, int]:
    """Map normalized column names (plus alias lookups) to column indices."""
    col_idx: dict[str, int] = {}
    for idx, col in enumerate(columns):
        key = col.strip().lower()
        col_idx.setdefault(key, idx)
        col_idx.setdefault(_norm_col(col), idx)
    return col_idx


def _get_val(row: list[str], col_idx: dict[str, int], aliases: tuple[str, ...]) -> str:
    for alias in aliases:
        idx = col_idx.get(alias.lower())
        if idx is None:
            idx = col_idx.get(_norm_col(alias))
        if idx is not None and idx < len(row):
            val = row[idx].strip()
            if val:
                return val
    return ""


def _extract_code_and_type(
    row: list[str],
    columns: list[str],
    col_idx: dict[str, int],
    desc: str,
    setting: str,
) -> tuple[str, str] | None:
    """Check CMS numbered code slots (code|1, code|2, ...) and generic code columns for a DRG."""
    # 1. Check numbered CMS v2 code|N / code|N|type pairs
    slot_nums: list[str] = []
    for col in columns:
        m = CODE_SLOT_PATTERN.match(col.strip())
        if m:
            slot_nums.append(m.group(1))
    for slot in slot_nums:
        code = _get_val(row, col_idx, (f"code|{slot}",))
        ctype = _get_val(row, col_idx, (f"code|{slot}|type",))
        if is_drg_record(ctype, code, desc, setting):
            return extract_drg_code(code, ctype), ctype

    # 2. Check generic single-column code / code_type aliases
    code = _get_val(
        row,
        col_idx,
        ("billing_code", "procedure_code", "ms_drg", "drg_code", "code", "service_code"),
    )
    ctype = _get_val(
        row,
        col_idx,
        ("billing_code_type", "code_type", "drg_type", "procedure_code_type"),
    )
    if is_drg_record(ctype, code, desc, setting):
        return extract_drg_code(code, ctype), ctype

    return None


def stream_mrf_csv(
    csv_path: Path,
    *,
    staging_dir: Path | None = None,
    hospital_ccn: str | None = None,
    batch_size: int = 10_000,
) -> IngestionDiagnostics:
    """Stream a tall or wide hospital MRF CSV file and write DRG rows to Parquet batches."""
    t0 = time.perf_counter()
    settings = get_settings()
    out_dir = staging_dir or settings.parquet_staging_dir
    ccn_override = normalize_ccn(hospital_ccn) if hospital_ccn else None

    rows_scanned = 0
    drg_rows_extracted = 0
    writer = ParquetBatchWriter(out_dir, file_prefix=csv_path.stem, batch_size=batch_size)

    with csv_path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        reader = csv.reader(fh)
        columns, meta = _detect_header_and_metadata(reader)
        col_idx = _build_column_index(columns)
        wide_groups, wide_notes = _detect_wide_payer_groups(columns)

        is_wide = len(wide_groups) > 0
        if is_wide:
            schema_layout = "cms_v2_wide_csv"
        elif meta:
            schema_layout = "cms_v2_tall_csv"
        else:
            schema_layout = "generic_tall_csv"

        meta_hosp_name = (
            meta.get("hospital_name")
            or meta.get("reporting_entity_name")
            or meta.get("facility_name")
        )
        meta_ccn = meta.get("ccn") or meta.get("provider_ccn") or meta.get("hospital_ccn")
        meta_eff_date = meta.get("last_updated_on") or meta.get("effective_date")

        for row in reader:
            if not any(cell.strip() for cell in row):
                continue
            rows_scanned += 1

            desc = _get_val(
                row,
                col_idx,
                ("description", "procedure_name", "drg_description", "service_description"),
            )
            setting_raw = _get_val(row, col_idx, ("setting", "service_setting", "care_setting"))
            code_pair = _extract_code_and_type(row, columns, col_idx, desc, setting_raw)
            if code_pair is None:
                continue
            billing_code, billing_code_type = code_pair

            setting = normalize_setting(setting_raw)
            billing_class = _get_val(row, col_idx, ("billing_class", "claim_type")) or None
            row_hosp_name = _get_val(row, col_idx, ("hospital_name", "facility_name", "provider_name")) or meta_hosp_name
            row_ccn_raw = _get_val(row, col_idx, ("hospital_ccn", "provider_ccn", "ccn")) or meta_ccn
            resolved_ccn = ccn_override or (normalize_ccn(row_ccn_raw) if row_ccn_raw else None)
            eff_date = _get_val(row, col_idx, ("effective_date", "last_updated_on", "service_date")) or meta_eff_date
            generic_notes = _get_val(row, col_idx, ("additional_generic_notes", "additional_notes")) or None

            gross = to_float(
                _get_val(row, col_idx, ("standard_charge|gross", "gross_charge", "standard_charge_gross"))
            )
            cash = to_float(
                _get_val(
                    row,
                    col_idx,
                    (
                        "standard_charge|discounted_cash",
                        "discounted_cash_price",
                        "discounted_cash",
                        "standard_charge_discounted_cash",
                    ),
                )
            )

            if is_wide:
                if gross is not None:
                    writer.add(
                        RawMRFRow(
                            hospital_ccn=resolved_ccn,
                            hospital_name=row_hosp_name,
                            source_file=csv_path.name,
                            schema_layout=schema_layout,
                            billing_code=billing_code,
                            billing_code_type=billing_code_type,
                            description=desc,
                            setting=setting,
                            payer_name="",
                            plan_name="",
                            rate_type="gross",
                            standard_charge_dollar=gross,
                            additional_notes=generic_notes,
                            billing_class=billing_class,
                            gross_charge=gross,
                            discounted_cash_price=cash,
                            methodology_raw="gross",
                            effective_date=eff_date,
                        )
                    )
                    drg_rows_extracted += 1
                if cash is not None:
                    writer.add(
                        RawMRFRow(
                            hospital_ccn=resolved_ccn,
                            hospital_name=row_hosp_name,
                            source_file=csv_path.name,
                            schema_layout=schema_layout,
                            billing_code=billing_code,
                            billing_code_type=billing_code_type,
                            description=desc,
                            setting=setting,
                            payer_name="",
                            plan_name="",
                            rate_type="cash",
                            standard_charge_dollar=cash,
                            additional_notes=generic_notes,
                            billing_class=billing_class,
                            gross_charge=gross,
                            discounted_cash_price=cash,
                            methodology_raw="discounted_cash",
                            effective_date=eff_date,
                        )
                    )
                    drg_rows_extracted += 1

                for (payer, plan), metric_cols in wide_groups.items():
                    def _metric(mname: str) -> str:
                        cidx = metric_cols.get(mname)
                        return row[cidx].strip() if cidx is not None and cidx < len(row) else ""

                    dollar = to_float(_metric("negotiated_dollar"))
                    pct = to_float(_metric("negotiated_percentage"))
                    algo = _metric("negotiated_algorithm")
                    meth_raw = _metric("methodology")
                    est_amt = to_float(_metric("estimated_amount"))
                    med_amt = to_float(_metric("median_amount"))
                    p10_amt = to_float(_metric("10th_percentile"))
                    p90_amt = to_float(_metric("90th_percentile"))
                    cnt_amt = to_int(_metric("count"))
                    note_idx = wide_notes.get((payer, plan))
                    payer_note = row[note_idx].strip() if note_idx is not None and note_idx < len(row) else ""

                    if (
                        dollar is None
                        and pct is None
                        and not algo
                        and est_amt is None
                        and med_amt is None
                    ):
                        continue

                    notes_joined = " | ".join(
                        p for p in (generic_notes, payer_note, f"algorithm={algo}" if algo else "") if p
                    )
                    writer.add(
                        RawMRFRow(
                            hospital_ccn=resolved_ccn,
                            hospital_name=row_hosp_name,
                            source_file=csv_path.name,
                            schema_layout=schema_layout,
                            billing_code=billing_code,
                            billing_code_type=billing_code_type,
                            description=desc,
                            setting=setting,
                            payer_name=payer,
                            plan_name=plan,
                            rate_type=normalize_rate_type(
                                meth_raw,
                                has_dollar=dollar is not None,
                                has_pct=pct is not None,
                                has_algorithm=bool(algo),
                            ),
                            standard_charge_dollar=dollar,
                            standard_charge_percentage=pct,
                            estimated_allowed_amount=est_amt,
                            median_allowed=med_amt,
                            p10_allowed=p10_amt,
                            p90_allowed=p90_amt,
                            claim_count=cnt_amt,
                            additional_notes=notes_joined or None,
                            billing_class=billing_class,
                            gross_charge=gross,
                            discounted_cash_price=cash,
                            methodology_raw=meth_raw or None,
                            effective_date=eff_date,
                        )
                    )
                    drg_rows_extracted += 1
            else:
                # Tall CMS / generic CSV row
                payer = _get_val(row, col_idx, ("payer_name", "payer", "insurer_name", "insurer"))
                plan = _get_val(row, col_idx, ("plan_name", "plan", "health_plan"))
                dollar = to_float(
                    _get_val(
                        row,
                        col_idx,
                        (
                            "standard_charge|negotiated_dollar",
                            "standard_charge_negotiated_dollar",
                            "negotiated_dollar",
                            "negotiated_rate",
                            "negotiated_price",
                        ),
                    )
                )
                pct = to_float(
                    _get_val(
                        row,
                        col_idx,
                        (
                            "standard_charge|negotiated_percentage",
                            "standard_charge_negotiated_percentage",
                            "negotiated_percentage",
                        ),
                    )
                )
                algo = _get_val(row, col_idx, ("standard_charge|negotiated_algorithm", "negotiated_algorithm"))
                meth_raw = _get_val(
                    row,
                    col_idx,
                    (
                        "standard_charge|methodology",
                        "standard_charge_methodology",
                        "methodology",
                        "payment_methodology",
                    ),
                )
                est_amt = to_float(_get_val(row, col_idx, ("estimated_amount", "estimated_allowed_amount")))
                med_amt = to_float(
                    _get_val(row, col_idx, ("median_amount", "median_allowed", "median_allowed_amount"))
                )
                p10_amt = to_float(
                    _get_val(row, col_idx, ("10th_percentile", "p10_allowed", "allowed_p10"))
                )
                p90_amt = to_float(
                    _get_val(row, col_idx, ("90th_percentile", "p90_allowed", "allowed_p90"))
                )
                cnt_amt = to_int(_get_val(row, col_idx, ("count", "claim_count")))

                # If row has no payer/negotiated values but has gross/cash, emit gross/cash appropriately
                if payer or dollar is not None or pct is not None or algo or med_amt is not None:
                    notes_joined = " | ".join(
                        p for p in (generic_notes, f"algorithm={algo}" if algo else "") if p
                    )
                    writer.add(
                        RawMRFRow(
                            hospital_ccn=resolved_ccn,
                            hospital_name=row_hosp_name,
                            source_file=csv_path.name,
                            schema_layout=schema_layout,
                            billing_code=billing_code,
                            billing_code_type=billing_code_type,
                            description=desc,
                            setting=setting,
                            payer_name=payer,
                            plan_name=plan,
                            rate_type=normalize_rate_type(
                                meth_raw,
                                has_dollar=dollar is not None,
                                has_pct=pct is not None,
                                has_algorithm=bool(algo),
                            ),
                            standard_charge_dollar=dollar,
                            standard_charge_percentage=pct,
                            estimated_allowed_amount=est_amt,
                            median_allowed=med_amt,
                            p10_allowed=p10_amt,
                            p90_allowed=p90_amt,
                            claim_count=cnt_amt,
                            additional_notes=notes_joined or None,
                            billing_class=billing_class,
                            gross_charge=gross,
                            discounted_cash_price=cash,
                            methodology_raw=meth_raw or None,
                            effective_date=eff_date,
                        )
                    )
                    drg_rows_extracted += 1
                else:
                    if gross is not None:
                        writer.add(
                            RawMRFRow(
                                hospital_ccn=resolved_ccn,
                                hospital_name=row_hosp_name,
                                source_file=csv_path.name,
                                schema_layout=schema_layout,
                                billing_code=billing_code,
                                billing_code_type=billing_code_type,
                                description=desc,
                                setting=setting,
                                rate_type="gross",
                                standard_charge_dollar=gross,
                                additional_notes=generic_notes,
                                billing_class=billing_class,
                                gross_charge=gross,
                                discounted_cash_price=cash,
                                methodology_raw="gross",
                                effective_date=eff_date,
                            )
                        )
                        drg_rows_extracted += 1
                    if cash is not None:
                        writer.add(
                            RawMRFRow(
                                hospital_ccn=resolved_ccn,
                                hospital_name=row_hosp_name,
                                source_file=csv_path.name,
                                schema_layout=schema_layout,
                                billing_code=billing_code,
                                billing_code_type=billing_code_type,
                                description=desc,
                                setting=setting,
                                rate_type="cash",
                                standard_charge_dollar=cash,
                                additional_notes=generic_notes,
                                billing_class=billing_class,
                                gross_charge=gross,
                                discounted_cash_price=cash,
                                methodology_raw="discounted_cash",
                                effective_date=eff_date,
                            )
                        )
                        drg_rows_extracted += 1

    written_paths = writer.close()
    elapsed = round(time.perf_counter() - t0, 4)
    peak_rss = get_peak_rss_mb()

    diag = IngestionDiagnostics(
        source_file=csv_path.name,
        schema_layout=schema_layout,
        rows_scanned=rows_scanned,
        drg_rows_extracted=drg_rows_extracted,
        parquet_files_written=[str(p) for p in written_paths],
        elapsed_seconds=elapsed,
        peak_rss_mb=peak_rss,
        hospital_ccn=ccn_override or (normalize_ccn(meta_ccn) if meta_ccn else None),
        hospital_name=meta_hosp_name,
    )
    logger.info(
        "CSV stream %s [%s]: rows_scanned=%d drg_rows=%d parquet_parts=%d elapsed=%.3fs peak_rss=%.1fMB",
        diag.source_file,
        diag.schema_layout,
        diag.rows_scanned,
        diag.drg_rows_extracted,
        len(diag.parquet_files_written),
        diag.elapsed_seconds,
        diag.peak_rss_mb,
    )
    return diag


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Stream-parse a hospital MRF CSV into Parquet.")
    parser.add_argument("csv_path", type=Path)
    parser.add_argument("--ccn", default=None)
    parser.add_argument("--staging-dir", type=Path, default=None)
    parser.add_argument("--batch-size", type=int, default=10_000)
    args = parser.parse_args()

    diag = stream_mrf_csv(
        args.csv_path,
        staging_dir=args.staging_dir,
        hospital_ccn=args.ccn,
        batch_size=args.batch_size,
    )
    print(diag.model_dump_json(indent=2))


if __name__ == "__main__":
    main()

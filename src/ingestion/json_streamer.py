"""Memory-bounded streaming JSON MRF parser using ijson."""

from __future__ import annotations

import argparse
import logging
import time
from pathlib import Path
from typing import Any

import ijson
from ijson.common import ObjectBuilder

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

ITEM_ARRAY_PREFIXES = (
    "standard_charge_information.item",
    "charge_information.item",
    "charges.item",
    "items.item",
    "item",
)


def _select_drg_code_info(item: dict[str, Any]) -> tuple[str, str] | None:
    """Extract (billing_code, billing_code_type) if the item contains any DRG code."""
    desc = item.get("description") or item.get("procedure_name") or item.get("service_description") or ""
    setting = item.get("setting") or item.get("service_setting") or ""

    code_infos = item.get("code_information")
    if isinstance(code_infos, list):
        for entry in code_infos:
            if not isinstance(entry, dict):
                continue
            code = entry.get("code") or entry.get("billing_code") or ""
            ctype = entry.get("type") or entry.get("code_type") or entry.get("billing_code_type") or ""
            if is_drg_record(ctype, code, desc, setting):
                return extract_drg_code(code, ctype), str(ctype).strip()

    # Legacy / vendor scalar code keys
    raw_code = (
        item.get("billing_code")
        or item.get("procedure_code")
        or item.get("ms_drg")
        or item.get("drg_code")
        or item.get("code")
        or ""
    )
    raw_type = (
        item.get("billing_code_type")
        or item.get("code_type")
        or item.get("type")
        or ""
    )
    if is_drg_record(raw_type, raw_code, desc, setting):
        return extract_drg_code(raw_code, raw_type), str(raw_type).strip()

    return None


def _extract_rows_from_json_item(
    item: dict[str, Any],
    *,
    source_file: str,
    schema_layout: str,
    hospital_ccn: str | None,
    hospital_name: str | None,
    effective_date: str | None,
) -> list[RawMRFRow]:
    """Flatten a single DRG item into one or more canonical RawMRFRow instances."""
    code_pair = _select_drg_code_info(item)
    if code_pair is None:
        return []
    billing_code, billing_code_type = code_pair
    desc = str(
        item.get("description")
        or item.get("procedure_name")
        or item.get("service_description")
        or ""
    ).strip()

    standard_charges = item.get("standard_charges")
    if not isinstance(standard_charges, list):
        # Legacy flat JSON item
        dollar = to_float(
            item.get("standard_charge_dollar")
            or item.get("negotiated_rate")
            or item.get("negotiated_dollar")
            or item.get("rate")
        )
        pct = to_float(item.get("standard_charge_percentage") or item.get("negotiated_percentage"))
        meth_raw = item.get("methodology") or item.get("payment_methodology")
        gross = to_float(item.get("gross_charge"))
        cash = to_float(item.get("discounted_cash") or item.get("discounted_cash_price"))
        return [
            RawMRFRow(
                hospital_ccn=hospital_ccn,
                hospital_name=hospital_name,
                source_file=source_file,
                schema_layout=schema_layout,
                billing_code=billing_code,
                billing_code_type=billing_code_type,
                description=desc,
                setting=normalize_setting(item.get("setting") or item.get("service_setting")),
                payer_name=str(item.get("payer_name") or item.get("payer") or "").strip(),
                plan_name=str(item.get("plan_name") or item.get("plan") or "").strip(),
                rate_type=normalize_rate_type(
                    meth_raw,
                    has_dollar=dollar is not None,
                    has_pct=pct is not None,
                ),
                standard_charge_dollar=dollar,
                standard_charge_percentage=pct,
                estimated_allowed_amount=to_float(item.get("estimated_amount") or item.get("estimated_allowed_amount")),
                median_allowed=to_float(item.get("median_amount") or item.get("median_allowed") or item.get("median_allowed_amount")),
                p10_allowed=to_float(item.get("10th_percentile") or item.get("p10_allowed") or item.get("allowed_p10")),
                p90_allowed=to_float(item.get("90th_percentile") or item.get("p90_allowed") or item.get("allowed_p90")),
                claim_count=to_int(item.get("count") or item.get("claim_count")),
                additional_notes=item.get("additional_notes") or item.get("additional_generic_notes"),
                billing_class=item.get("billing_class"),
                gross_charge=gross,
                discounted_cash_price=cash,
                methodology_raw=str(meth_raw).strip() if meth_raw else None,
                effective_date=str(item.get("effective_date") or effective_date or "").strip() or None,
            )
        ]

    rows: list[RawMRFRow] = []
    for ch in standard_charges:
        if not isinstance(ch, dict):
            continue
        setting = normalize_setting(ch.get("setting") or ch.get("service_setting"))
        billing_class = str(ch.get("billing_class") or "").strip() or None
        gross = to_float(ch.get("gross_charge") or ch.get("gross"))
        cash = to_float(ch.get("discounted_cash") or ch.get("discounted_cash_price"))
        generic_notes = ch.get("additional_generic_notes") or ch.get("additional_notes")

        if gross is not None:
            rows.append(
                RawMRFRow(
                    hospital_ccn=hospital_ccn,
                    hospital_name=hospital_name,
                    source_file=source_file,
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
                    effective_date=effective_date,
                )
            )
        if cash is not None:
            rows.append(
                RawMRFRow(
                    hospital_ccn=hospital_ccn,
                    hospital_name=hospital_name,
                    source_file=source_file,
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
                    effective_date=effective_date,
                )
            )

        payers_info = ch.get("payers_information") or ch.get("payers") or ch.get("negotiated_rates")
        if isinstance(payers_info, list) and payers_info:
            for p in payers_info:
                if not isinstance(p, dict):
                    continue
                dollar = to_float(
                    p.get("standard_charge_dollar")
                    or p.get("negotiated_dollar")
                    or p.get("negotiated_rate")
                )
                pct = to_float(
                    p.get("standard_charge_percentage") or p.get("negotiated_percentage")
                )
                algo = p.get("standard_charge_algorithm") or p.get("algorithm")
                meth_raw = p.get("methodology") or ch.get("methodology")
                rate_type = normalize_rate_type(
                    meth_raw,
                    has_dollar=dollar is not None,
                    has_pct=pct is not None,
                    has_algorithm=bool(algo),
                )
                notes_parts = [
                    str(n).strip()
                    for n in (
                        generic_notes,
                        p.get("additional_payer_notes"),
                        p.get("additional_notes"),
                        f"algorithm={algo}" if algo else None,
                    )
                    if n is not None and str(n).strip()
                ]
                rows.append(
                    RawMRFRow(
                        hospital_ccn=hospital_ccn,
                        hospital_name=hospital_name,
                        source_file=source_file,
                        schema_layout=schema_layout,
                        billing_code=billing_code,
                        billing_code_type=billing_code_type,
                        description=desc,
                        setting=normalize_setting(p.get("setting") or setting),
                        payer_name=str(p.get("payer_name") or p.get("payer") or "").strip(),
                        plan_name=str(p.get("plan_name") or p.get("plan") or "").strip(),
                        rate_type=rate_type,
                        standard_charge_dollar=dollar,
                        standard_charge_percentage=pct,
                        estimated_allowed_amount=to_float(
                            p.get("estimated_amount")
                            or p.get("estimated_allowed_amount")
                            or ch.get("estimated_amount")
                        ),
                        median_allowed=to_float(
                            p.get("median_amount")
                            or p.get("median_allowed")
                            or p.get("median_allowed_amount")
                        ),
                        p10_allowed=to_float(
                            p.get("10th_percentile")
                            or p.get("p10_allowed")
                            or p.get("allowed_p10")
                        ),
                        p90_allowed=to_float(
                            p.get("90th_percentile")
                            or p.get("p90_allowed")
                            or p.get("allowed_p90")
                        ),
                        claim_count=to_int(p.get("count") or p.get("claim_count")),
                        additional_notes=" | ".join(notes_parts) if notes_parts else None,
                        billing_class=str(p.get("billing_class") or billing_class or "").strip() or None,
                        gross_charge=gross,
                        discounted_cash_price=cash,
                        methodology_raw=str(meth_raw).strip() if meth_raw else None,
                        effective_date=str(p.get("effective_date") or effective_date or "").strip() or None,
                    )
                )
        elif ch.get("payer_name") or ch.get("negotiated_rate") is not None or ch.get("standard_charge_dollar") is not None:
            dollar = to_float(ch.get("standard_charge_dollar") or ch.get("negotiated_rate"))
            pct = to_float(ch.get("standard_charge_percentage"))
            meth_raw = ch.get("methodology")
            rows.append(
                RawMRFRow(
                    hospital_ccn=hospital_ccn,
                    hospital_name=hospital_name,
                    source_file=source_file,
                    schema_layout=schema_layout,
                    billing_code=billing_code,
                    billing_code_type=billing_code_type,
                    description=desc,
                    setting=setting,
                    payer_name=str(ch.get("payer_name") or "").strip(),
                    plan_name=str(ch.get("plan_name") or "").strip(),
                    rate_type=normalize_rate_type(
                        meth_raw,
                        has_dollar=dollar is not None,
                        has_pct=pct is not None,
                    ),
                    standard_charge_dollar=dollar,
                    standard_charge_percentage=pct,
                    estimated_allowed_amount=to_float(ch.get("estimated_amount")),
                    median_allowed=to_float(ch.get("median_amount") or ch.get("median_allowed")),
                    p10_allowed=to_float(ch.get("10th_percentile") or ch.get("p10_allowed")),
                    p90_allowed=to_float(ch.get("90th_percentile") or ch.get("p90_allowed")),
                    claim_count=to_int(ch.get("count") or ch.get("claim_count")),
                    additional_notes=generic_notes,
                    billing_class=billing_class,
                    gross_charge=gross,
                    discounted_cash_price=cash,
                    methodology_raw=str(meth_raw).strip() if meth_raw else None,
                    effective_date=effective_date,
                )
            )
    return rows


def stream_mrf_json(
    json_path: Path,
    *,
    staging_dir: Path | None = None,
    hospital_ccn: str | None = None,
    batch_size: int = 10_000,
) -> IngestionDiagnostics:
    """Stream a hospital MRF JSON file with ijson and write DRG rows to Parquet batches."""
    t0 = time.perf_counter()
    settings = get_settings()
    out_dir = staging_dir or settings.parquet_staging_dir
    ccn_norm = normalize_ccn(hospital_ccn) if hospital_ccn else None

    meta: dict[str, Any] = {}
    rows_scanned = 0
    drg_rows_extracted = 0
    detected_layout = "cms_v2_json"
    writer = ParquetBatchWriter(out_dir, file_prefix=json_path.stem, batch_size=batch_size)

    builder: ObjectBuilder | None = None
    depth = 0
    active_item_prefix: str | None = None

    with json_path.open("rb") as fh:
        for prefix, event, value in ijson.parse(fh, use_float=True):
            if builder is None:
                if event == "start_map" and prefix in ITEM_ARRAY_PREFIXES:
                    active_item_prefix = prefix
                    if prefix == "item":
                        detected_layout = "legacy_json_array"
                    elif str(meta.get("version", "")).startswith("3"):
                        detected_layout = "cms_v3_2026_json"
                    elif prefix == "standard_charge_information.item":
                        detected_layout = "cms_v2_json"
                    else:
                        detected_layout = "vendor_nested_json"

                    builder = ObjectBuilder()
                    builder.event(event, value)
                    depth = 1
                elif "." not in prefix and event in ("string", "number", "boolean"):
                    meta[prefix] = value
                elif prefix in ("license_information.license_number", "hospital_metadata.ccn") and event == "string":
                    meta[prefix] = value
            else:
                builder.event(event, value)
                if event in ("start_map", "start_array"):
                    depth += 1
                elif event in ("end_map", "end_array"):
                    depth -= 1
                    if depth == 0:
                        item = builder.value
                        builder = None
                        rows_scanned += 1
                        if isinstance(item, dict):
                            resolved_name = (
                                meta.get("hospital_name")
                                or meta.get("reporting_entity_name")
                                or meta.get("facility_name")
                            )
                            raw_ccn_meta = (
                                meta.get("ccn")
                                or meta.get("provider_ccn")
                                or meta.get("hospital_ccn")
                            )
                            resolved_ccn = ccn_norm or (
                                normalize_ccn(raw_ccn_meta) if raw_ccn_meta else None
                            )
                            version_str = str(meta.get("version") or "").strip()
                            if version_str.startswith("3"):
                                detected_layout = "cms_v3_2026_json"
                            eff_date = meta.get("last_updated_on") or meta.get("effective_date")

                            extracted = _extract_rows_from_json_item(
                                item,
                                source_file=json_path.name,
                                schema_layout=detected_layout,
                                hospital_ccn=resolved_ccn,
                                hospital_name=str(resolved_name).strip() if resolved_name else None,
                                effective_date=str(eff_date).strip() if eff_date else None,
                            )
                            if extracted:
                                drg_rows_extracted += len(extracted)
                                writer.add_many(extracted)

    written_paths = writer.close()
    elapsed = round(time.perf_counter() - t0, 4)
    peak_rss = get_peak_rss_mb()

    resolved_name_final = (
        meta.get("hospital_name")
        or meta.get("reporting_entity_name")
        or meta.get("facility_name")
    )
    resolved_ccn_final = ccn_norm or (
        normalize_ccn(meta.get("ccn") or meta.get("provider_ccn") or meta.get("hospital_ccn"))
        if (meta.get("ccn") or meta.get("provider_ccn") or meta.get("hospital_ccn"))
        else None
    )

    diag = IngestionDiagnostics(
        source_file=json_path.name,
        schema_layout=detected_layout,
        rows_scanned=rows_scanned,
        drg_rows_extracted=drg_rows_extracted,
        parquet_files_written=[str(p) for p in written_paths],
        elapsed_seconds=elapsed,
        peak_rss_mb=peak_rss,
        hospital_ccn=resolved_ccn_final,
        hospital_name=str(resolved_name_final).strip() if resolved_name_final else None,
    )
    logger.info(
        "JSON stream %s [%s]: items_scanned=%d drg_rows=%d parquet_parts=%d elapsed=%.3fs peak_rss=%.1fMB",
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
    parser = argparse.ArgumentParser(description="Stream-parse a hospital MRF JSON into Parquet.")
    parser.add_argument("json_path", type=Path)
    parser.add_argument("--ccn", default=None)
    parser.add_argument("--staging-dir", type=Path, default=None)
    parser.add_argument("--batch-size", type=int, default=10_000)
    args = parser.parse_args()

    diag = stream_mrf_json(
        args.json_path,
        staging_dir=args.staging_dir,
        hospital_ccn=args.ccn,
        batch_size=args.batch_size,
    )
    print(diag.model_dump_json(indent=2))


if __name__ == "__main__":
    main()

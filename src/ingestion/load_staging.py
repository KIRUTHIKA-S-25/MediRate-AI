"""Stream-load staged Parquet MRF files into DuckDB raw_mrf_drg."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Sequence

from config.settings import get_settings
from src.acquisition.download_mrfs import compute_sha256
from src.db.schema import get_connection, initialize_database
from src.ingestion.csv_streamer import stream_mrf_csv
from src.ingestion.json_streamer import stream_mrf_json
from src.ingestion.models import IngestionDiagnostics


def _resolve_parquet_files(parquet_input: Path | Sequence[Path]) -> list[str]:
    if isinstance(parquet_input, Path):
        if parquet_input.is_dir():
            return sorted(str(p) for p in parquet_input.glob("*.parquet"))
        return [str(parquet_input)]
    paths: list[str] = []
    for p in parquet_input:
        if p.is_dir():
            paths.extend(sorted(str(x) for x in p.glob("*.parquet")))
        elif p.exists():
            paths.append(str(p))
    return paths


def load_parquet_to_duckdb(
    parquet_input: Path | Sequence[Path] | None = None,
    db_path: Path | str | None = None,
    *,
    source_file_hash: str | None = None,
    source_url: str | None = None,
    replace_source_files: bool = True,
) -> int:
    """Load staged Parquet files into DuckDB raw_mrf_drg using native DuckDB read_parquet()."""
    settings = get_settings()
    target = parquet_input if parquet_input is not None else settings.parquet_staging_dir
    parquet_files = _resolve_parquet_files(target)
    if not parquet_files:
        return 0

    initialize_database(db_path)
    conn = get_connection(db_path)
    try:
        if replace_source_files:
            conn.execute(
                """
                DELETE FROM raw_mrf_drg
                WHERE source_file_name IN (
                    SELECT DISTINCT source_file
                    FROM read_parquet(?)
                )
                """,
                [parquet_files],
            )

        count_before = conn.execute("SELECT COUNT(*) FROM raw_mrf_drg").fetchone()[0]
        conn.execute(
            """
            INSERT INTO raw_mrf_drg (
                raw_id,
                hospital_id,
                source_file_name,
                source_file_hash,
                source_url,
                schema_version,
                hospital_name_raw,
                provider_ccn_raw,
                code_type_raw,
                code_raw,
                description_raw,
                payer_name_raw,
                plan_name_raw,
                billing_class_raw,
                setting_raw,
                methodology_raw,
                standard_charge_dollar_raw,
                standard_charge_percentage_raw,
                gross_charge_raw,
                discounted_cash_price_raw,
                estimated_amount_raw,
                median_allowed_amount_raw,
                allowed_p10_raw,
                allowed_p90_raw,
                claim_count_raw,
                effective_date_raw,
                extra_attributes
            )
            SELECT
                md5(
                    concat_ws(
                        '|',
                        p.source_file,
                        COALESCE(p.hospital_ccn, ''),
                        p.billing_code,
                        p.billing_code_type,
                        p.setting,
                        p.payer_name,
                        p.plan_name,
                        p.rate_type,
                        CAST(row_number() OVER () AS VARCHAR)
                    )
                ) AS raw_id,
                h.hospital_id AS hospital_id,
                p.source_file AS source_file_name,
                ? AS source_file_hash,
                ? AS source_url,
                p.schema_layout AS schema_version,
                p.hospital_name AS hospital_name_raw,
                p.hospital_ccn AS provider_ccn_raw,
                p.billing_code_type AS code_type_raw,
                p.billing_code AS code_raw,
                p.description AS description_raw,
                p.payer_name AS payer_name_raw,
                p.plan_name AS plan_name_raw,
                p.billing_class AS billing_class_raw,
                p.setting AS setting_raw,
                COALESCE(p.methodology_raw, p.rate_type) AS methodology_raw,
                p.standard_charge_dollar AS standard_charge_dollar_raw,
                p.standard_charge_percentage AS standard_charge_percentage_raw,
                p.gross_charge AS gross_charge_raw,
                p.discounted_cash_price AS discounted_cash_price_raw,
                p.estimated_allowed_amount AS estimated_amount_raw,
                p.median_allowed AS median_allowed_amount_raw,
                p.p10_allowed AS allowed_p10_raw,
                p.p90_allowed AS allowed_p90_raw,
                CAST(p.claim_count AS INTEGER) AS claim_count_raw,
                p.effective_date AS effective_date_raw,
                json_object('rate_type', p.rate_type, 'additional_notes', p.additional_notes) AS extra_attributes
            FROM read_parquet(?) p
            LEFT JOIN dim_hospitals h
                ON p.hospital_ccn IS NOT NULL AND p.hospital_ccn = h.ccn
            """,
            [source_file_hash, source_url, parquet_files],
        )
        count_after = conn.execute("SELECT COUNT(*) FROM raw_mrf_drg").fetchone()[0]
        return int(count_after - count_before)
    finally:
        conn.close()


def ingest_mrf_file(
    mrf_path: Path,
    *,
    db_path: Path | str | None = None,
    staging_dir: Path | None = None,
    hospital_ccn: str | None = None,
    source_url: str | None = None,
    batch_size: int = 10_000,
) -> tuple[IngestionDiagnostics, int]:
    """Stream-parse an MRF (.json or .csv) to Parquet and load into DuckDB raw_mrf_drg."""
    suffix = mrf_path.suffix.lower()
    if suffix == ".json":
        diag = stream_mrf_json(
            mrf_path,
            staging_dir=staging_dir,
            hospital_ccn=hospital_ccn,
            batch_size=batch_size,
        )
    elif suffix == ".csv":
        diag = stream_mrf_csv(
            mrf_path,
            staging_dir=staging_dir,
            hospital_ccn=hospital_ccn,
            batch_size=batch_size,
        )
    else:
        raise ValueError(f"Unsupported MRF file extension: {mrf_path.suffix}")

    parquet_paths = [Path(p) for p in diag.parquet_files_written]
    file_hash = compute_sha256(mrf_path)
    loaded = load_parquet_to_duckdb(
        parquet_paths,
        db_path=db_path,
        source_file_hash=file_hash,
        source_url=source_url,
    )
    return diag, loaded


def main() -> None:
    parser = argparse.ArgumentParser(description="Load staged Parquet files into DuckDB raw_mrf_drg.")
    parser.add_argument("--staging-dir", type=Path, default=None)
    parser.add_argument("--db-path", type=Path, default=None)
    args = parser.parse_args()

    loaded = load_parquet_to_duckdb(args.staging_dir, db_path=args.db_path)
    print(f"Loaded {loaded} rows into raw_mrf_drg")


if __name__ == "__main__":
    main()

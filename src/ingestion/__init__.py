"""Streaming CSV/JSON MRF ingestion into Parquet staging and DuckDB raw_mrf_drg."""

from typing import Any

__all__ = [
    "IngestionDiagnostics",
    "ParquetBatchWriter",
    "RawMRFRow",
    "ingest_mrf_file",
    "is_drg_record",
    "load_parquet_to_duckdb",
    "stream_mrf_csv",
    "stream_mrf_json",
]

_EXPORT_MAP = {
    "IngestionDiagnostics": "src.ingestion.models",
    "RawMRFRow": "src.ingestion.models",
    "ParquetBatchWriter": "src.ingestion.common",
    "is_drg_record": "src.ingestion.common",
    "stream_mrf_json": "src.ingestion.json_streamer",
    "stream_mrf_csv": "src.ingestion.csv_streamer",
    "load_parquet_to_duckdb": "src.ingestion.load_staging",
    "ingest_mrf_file": "src.ingestion.load_staging",
}


def __getattr__(name: str) -> Any:
    mod_name = _EXPORT_MAP.get(name)
    if mod_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod = __import__(mod_name, fromlist=[name])
    return getattr(mod, name)

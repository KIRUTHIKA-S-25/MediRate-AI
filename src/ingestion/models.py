"""Canonical Pydantic models and diagnostics for streaming MRF ingestion."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

SettingLiteral = Literal["inpatient", "outpatient", "both"]
RateTypeLiteral = Literal[
    "gross",
    "cash",
    "negotiated_dollar",
    "negotiated_pct",
    "per_diem",
    "algorithm",
    "other",
]


class RawMRFRow(BaseModel):
    """Canonical normalized-schema row extracted during streaming MRF ingestion."""

    hospital_ccn: str | None = None
    source_file: str
    schema_layout: str
    billing_code: str
    billing_code_type: str = ""
    description: str = ""
    setting: SettingLiteral = "inpatient"
    payer_name: str = ""
    plan_name: str = ""
    rate_type: RateTypeLiteral = "other"
    standard_charge_dollar: float | None = None
    standard_charge_percentage: float | None = None
    estimated_allowed_amount: float | None = None
    median_allowed: float | None = None
    p10_allowed: float | None = None
    p90_allowed: float | None = None
    claim_count: int | None = None
    additional_notes: str | None = None

    # Optional contextual metadata for downstream DuckDB loading & normalization
    hospital_name: str | None = None
    billing_class: str | None = None
    gross_charge: float | None = None
    discounted_cash_price: float | None = None
    methodology_raw: str | None = None
    effective_date: str | None = None


class IngestionDiagnostics(BaseModel):
    """Streaming ingestion telemetry and memory diagnostics."""

    source_file: str
    schema_layout: str
    rows_scanned: int = 0
    drg_rows_extracted: int = 0
    parquet_files_written: list[str] = Field(default_factory=list)
    elapsed_seconds: float = 0.0
    peak_rss_mb: float = 0.0
    hospital_ccn: str | None = None
    hospital_name: str | None = None

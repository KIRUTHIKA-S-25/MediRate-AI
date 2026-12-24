"""Centralized configuration for inpatient MS-DRG MRF analysis."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from pydantic import BaseModel, Field


PROJECT_ROOT = Path(__file__).resolve().parent.parent


class TargetDRGConfig(BaseModel):
    """Metadata for prioritized high-volume / high-spend MS-DRGs."""

    ms_drg: str
    severity_family: str
    severity_tier: str
    label: str


DEFAULT_TARGET_DRGS: tuple[TargetDRGConfig, ...] = (
    TargetDRGConfig(
        ms_drg="871",
        severity_family="871-872",
        severity_tier="MCC",
        label="Septicemia or Severe Sepsis w/o MV >96 Hours w MCC",
    ),
    TargetDRGConfig(
        ms_drg="872",
        severity_family="871-872",
        severity_tier="no CC/MCC",
        label="Septicemia or Severe Sepsis w/o MV >96 Hours w/o MCC",
    ),
    TargetDRGConfig(
        ms_drg="470",
        severity_family="469-470",
        severity_tier="no CC/MCC",
        label="Major Hip and Knee Joint Replacement or Reattachment w/o MCC",
    ),
    TargetDRGConfig(
        ms_drg="469",
        severity_family="469-470",
        severity_tier="MCC",
        label="Major Hip and Knee Joint Replacement or Reattachment w MCC",
    ),
    TargetDRGConfig(
        ms_drg="291",
        severity_family="291-293",
        severity_tier="MCC",
        label="Heart Failure and Shock w MCC",
    ),
    TargetDRGConfig(
        ms_drg="292",
        severity_family="291-293",
        severity_tier="CC",
        label="Heart Failure and Shock w CC",
    ),
    TargetDRGConfig(
        ms_drg="293",
        severity_family="291-293",
        severity_tier="no CC/MCC",
        label="Heart Failure and Shock w/o CC/MCC",
    ),
    TargetDRGConfig(
        ms_drg="064",
        severity_family="064-066",
        severity_tier="MCC",
        label="Intracranial Hemorrhage or Cerebral Infarction w MCC",
    ),
    TargetDRGConfig(
        ms_drg="065",
        severity_family="064-066",
        severity_tier="CC",
        label="Intracranial Hemorrhage or Cerebral Infarction w CC or tPA 24 Hrs",
    ),
    TargetDRGConfig(
        ms_drg="066",
        severity_family="064-066",
        severity_tier="no CC/MCC",
        label="Intracranial Hemorrhage or Cerebral Infarction w/o CC/MCC",
    ),
)


class GhostRateThresholds(BaseModel):
    """Thresholds for identifying sentinel, placeholder, or impossible MRF rates."""

    min_valid_case_rate: float = 100.0
    low_sentinel_max: float = 1.0
    high_sentinel_min: float = 999_999.0
    repeated_nine_min: float = 99_999.0
    max_plausible_case_rate: float = 2_500_000.0
    max_charge_to_allowed_ratio: float = 6.0
    min_percentage_rate: float = 0.5
    max_percentage_rate: float = 500.0


class NormalizationConfig(BaseModel):
    """Parameters for normalizing mixed MRF payment methodologies to $/case."""

    medicare_base_rate: float = 6_624.0
    medicare_labor_share: float = 0.676
    medicare_non_labor_share: float = 0.324
    default_gmlos_fallback: float = 4.0
    per_diem_sensitivity_low_factor: float = 0.75
    per_diem_sensitivity_high_factor: float = 1.25
    pct_charge_sensitivity_low_factor: float = 0.85
    pct_charge_sensitivity_high_factor: float = 1.15


class AnomalyDetectionConfig(BaseModel):
    """Statistical, ML, and structural anomaly thresholds."""

    min_peer_group_size: int = 3
    min_claim_count_for_paid_check: int = 11
    iqr_multiplier: float = 1.5
    mad_z_threshold: float = 3.5
    materiality_dollar_gap: float = 3_000.0
    paid_divergence_pct_threshold: float = 0.40
    paid_dispersion_p90_p10_ratio: float = 3.0
    gross_peer_multiple_threshold: float = 4.0
    isolation_forest_contamination: float = 0.08
    isolation_forest_random_state: int = 42
    high_medicare_pct_threshold: float = 300.0
    lead_disclaimer_text: str = (
        "Investigation lead only — rate variation does not establish overpayment."
    )


class Settings(BaseModel):
    """Top-level application settings."""

    project_root: Path = PROJECT_ROOT
    data_dir: Path = PROJECT_ROOT / "data"
    raw_mrfs_dir: Path = PROJECT_ROOT / "data" / "raw_mrfs"
    cms_reference_dir: Path = PROJECT_ROOT / "data" / "cms_reference"
    parquet_staging_dir: Path = PROJECT_ROOT / "data" / "parquet_staging"
    duckdb_path: Path = Field(
        default_factory=lambda: Path(
            os.getenv(
                "MEDIRATE_DUCKDB_PATH",
                str(PROJECT_ROOT / "data" / "medirate.duckdb"),
            )
        )
    )

    # Core focus DRGs (plus full severity families)
    primary_target_drgs: tuple[str, ...] = ("871", "470", "291", "064")
    target_drg_catalog: tuple[TargetDRGConfig, ...] = DEFAULT_TARGET_DRGS

    ghost_thresholds: GhostRateThresholds = Field(default_factory=GhostRateThresholds)
    normalization: NormalizationConfig = Field(default_factory=NormalizationConfig)
    anomalies: AnomalyDetectionConfig = Field(default_factory=AnomalyDetectionConfig)

    # Streaming and HTTP defaults
    json_stream_chunk_size: int = 5_000
    csv_stream_chunk_size: int = 25_000
    http_timeout_seconds: float = 60.0

    def ensure_directories(self) -> None:
        """Create required data directories if they do not exist."""
        for directory in (
            self.data_dir,
            self.raw_mrfs_dir,
            self.cms_reference_dir,
            self.parquet_staging_dir,
            self.duckdb_path.parent,
        ):
            directory.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance with data directories ensured."""
    cfg = Settings()
    cfg.ensure_directories()
    return cfg


settings = get_settings()

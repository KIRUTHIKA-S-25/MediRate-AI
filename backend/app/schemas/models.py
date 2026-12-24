"""Pydantic schemas for request validation and API responses."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    llm_enabled: bool
    active_dataset_id: Optional[int] = None


class DatasetSummary(BaseModel):
    id: int
    filename: str
    file_type: str
    schema_version: str = "generic"
    data_source: str = "uploaded_mrf"
    status: str
    is_synthetic: bool
    uploaded_at: str
    preprocessed_at: Optional[str] = None
    anomalies_detected_at: Optional[str] = None
    raw_row_count: int
    valid_row_count: int
    duplicate_count: int
    excluded_count: int
    ghost_rate_count: int = 0
    code_mixup_count: int = 0
    methodology_converted_count: int = 0
    column_mapping: Dict[str, str] = Field(default_factory=dict)
    unmapped_columns: List[str] = Field(default_factory=list)
    notes: Optional[str] = None


class UploadResponse(BaseModel):
    dataset_id: int
    filename: str
    file_type: str
    schema_version: str = "generic"
    is_synthetic: bool
    raw_row_count: int
    source_columns: List[str]
    column_mapping: Dict[str, str]
    missing_required_fields: List[str]
    unmapped_columns: List[str]
    preview_rows: List[Dict[str, Any]]
    warnings: List[str] = Field(default_factory=list)
    message: str


class IngestLocalRequest(BaseModel):
    file_path: str = Field(..., description="Absolute path to a local CSV or JSON MRF file")
    is_synthetic: bool = False
    notes: Optional[str] = None
    filter_codes: Optional[List[str]] = Field(
        default=None,
        description="Optional list of MS-DRG / procedure codes to retain during streaming (e.g. ['871','470','291','064'])",
    )
    run_pipeline: bool = True


class PreprocessRequest(BaseModel):
    dataset_id: Optional[int] = None
    column_mapping: Optional[Dict[str, str]] = None


class PreprocessResponse(BaseModel):
    dataset_id: int
    raw_row_count: int
    valid_row_count: int
    duplicate_count: int
    excluded_count: int
    ghost_rate_count: int = 0
    code_mixup_count: int = 0
    methodology_converted_count: int = 0
    missing_value_counts: Dict[str, int]
    exclusion_breakdown: Dict[str, int]
    currency_counts: Dict[str, int]
    billing_class_counts: Dict[str, int]
    service_setting_counts: Dict[str, int]
    methodology_counts: Dict[str, int] = Field(default_factory=dict)
    code_type_counts: Dict[str, int] = Field(default_factory=dict)
    comparable_group_count: int
    column_mapping: Dict[str, str]
    warnings: List[str]
    message: str


class DetectAnomaliesRequest(BaseModel):
    dataset_id: Optional[int] = None
    iqr_multiplier: float = Field(default=1.5, ge=0.5, le=5.0)
    contamination: float = Field(default=0.08, ge=0.01, le=0.4)
    min_comparable_records: int = Field(default=4, ge=3, le=50)
    use_isolation_forest: bool = True
    peer_adjust: bool = False


class DetectAnomaliesResponse(BaseModel):
    dataset_id: int
    total_evaluated: int
    total_comparable: int
    insufficient_peer_records: int
    iqr_flagged_count: int
    isolation_forest_flagged_count: int
    both_flagged_count: int
    severity_inversion_count: int = 0
    charge_inflation_count: int = 0
    ghost_rate_count: int = 0
    code_mixup_count: int = 0
    total_potential_anomalies: int
    statistical_anomaly_count: int = 0
    total_exposure_vs_median: float = 0.0
    total_exposure_vs_medicare: float = 0.0
    high_priority_count: int = 0
    medium_priority_count: int = 0
    low_priority_count: int = 0
    flagged_percentage: float
    iqr_multiplier: float
    contamination: float
    min_comparable_records: int
    peer_adjust: bool = False
    notice: str
    message: str


class DispositionUpdateRequest(BaseModel):
    disposition_status: str = Field(
        ...,
        pattern="^(Unreviewed|Under Review|Confirmed Lead|False Positive)$",
    )
    reviewer_name: Optional[str] = Field(default=None, max_length=120)
    reviewer_notes: Optional[str] = Field(default=None, max_length=2000)

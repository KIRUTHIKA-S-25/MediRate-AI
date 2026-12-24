"""Data quality checks, ghost-rate filtering, and quarantine routing."""

from typing import Any

__all__ = [
    "QualityAuditSummary",
    "RowValidationResult",
    "audit_raw_mrf_drg",
    "validate_raw_row",
]


def __getattr__(name: str) -> Any:
    if name in __all__:
        from src.quality import validator

        return getattr(validator, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

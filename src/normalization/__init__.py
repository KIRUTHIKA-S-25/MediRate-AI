"""Dollars-per-case ($/case) methodology normalization and sensitivity bounds."""

from typing import Any

__all__ = [
    "NormalizationSummary",
    "NormalizedRateRecord",
    "convert_clean_row_to_case_rate",
    "normalize_clean_rates",
]


def __getattr__(name: str) -> Any:
    if name in __all__:
        from src.normalization import normalize_rates

        return getattr(normalize_rates, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

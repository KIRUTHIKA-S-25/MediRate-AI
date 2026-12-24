"""Medicare IPPS and wage-adjusted peer benchmarking."""

from typing import Any

__all__ = [
    "BenchmarkSummary",
    "assign_peer_groups",
    "compute_medicare_expected_payment",
    "compute_robust_stats",
    "compute_robust_z",
    "compute_wage_adjusted_dollars",
    "populate_benchmarks",
]


def __getattr__(name: str) -> Any:
    if name in __all__:
        from src.benchmarks import compute_benchmarks

        return getattr(compute_benchmarks, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

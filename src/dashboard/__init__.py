"""Streamlit and Plotly public-safe audit dashboard."""

from typing import Any

__all__ = [
    "export_anonymized_findings",
    "generate_presentation_outline",
    "get_2026_paid_vs_contracted",
    "get_anomaly_explorer_rows",
    "get_executive_kpis",
    "get_hospital_drg_heatmap",
    "get_peer_distribution_for_anomaly",
    "get_quality_scorecard_and_mix",
    "get_severity_ladder_data",
    "get_top_drg_landscape",
]


def __getattr__(name: str) -> Any:
    if name == "generate_presentation_outline":
        from src.dashboard import generate_presentation

        return generate_presentation.generate_presentation_outline
    if name in __all__:
        from src.dashboard import data_access

        return getattr(data_access, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

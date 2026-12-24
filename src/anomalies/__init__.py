"""Statistical, ML, and structural MS-DRG anomaly detection and explainability."""

from typing import Any

__all__ = [
    "AnomalyDetectionSummary",
    "AnomalyExplanation",
    "LEAD_DISCLAIMER",
    "build_anomaly_explanation",
    "detect_anomalies",
    "select_target_drgs",
]

_EXPORT_MAP = {
    "AnomalyDetectionSummary": "src.anomalies.detector",
    "detect_anomalies": "src.anomalies.detector",
    "select_target_drgs": "src.anomalies.detector",
    "AnomalyExplanation": "src.anomalies.explainer",
    "LEAD_DISCLAIMER": "src.anomalies.explainer",
    "build_anomaly_explanation": "src.anomalies.explainer",
}


def __getattr__(name: str) -> Any:
    mod_name = _EXPORT_MAP.get(name)
    if mod_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod = __import__(mod_name, fromlist=[name])
    return getattr(mod, name)

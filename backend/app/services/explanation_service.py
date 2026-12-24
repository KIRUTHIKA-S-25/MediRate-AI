"""Modular explainability service with PS2 DRG root-cause hypotheses.

Defaults to a deterministic, evidence-based explanation engine (no API key needed).
Includes a clean provider interface for optional LLM integration that ONLY explains
already-computed numerical evidence and never invents medical, contractual, or financial facts.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from app.utils.config import LLM_API_KEY, LLM_ENABLED, LLM_MODEL, LLM_PROVIDER

AUDIT_NOTICE = (
    "A flagged rate indicates a statistical, model-based, or structural pricing deviation within a comparable "
    "peer group. It is NOT evidence of fraud, overbilling, or wrongdoing and requires manual "
    "auditor review of contract terms, case mix, and facility modifiers."
)


def _fmt_money(amount: Optional[float], currency: str) -> str:
    if amount is None:
        return "N/A"
    if currency.upper() == "USD":
        return f"${amount:,.2f}"
    if currency.upper() == "EUR":
        return f"€{amount:,.2f}"
    if currency.upper() == "GBP":
        return f"£{amount:,.2f}"
    if currency.upper() == "INR":
        return f"₹{amount:,.2f}"
    return f"{currency.upper()} {amount:,.2f}"


def _build_root_cause_hypothesis(evidence: Dict[str, Any]) -> str:
    if evidence.get("ghost_rate_flag"):
        return "Likely placeholder/sentinel MRF entry (e.g., default $0.01 or $9,999,999 system value), not an actual contracted payment."
    if evidence.get("code_mixup_flag"):
        return "Likely DRG grouper mismatch (APR-DRG reported alongside MS-DRG codes). Re-map or exclude before MS-DRG benchmarking."
    if evidence.get("severity_inversion_flag"):
        return "Possible contract carve-out mismatch, per-diem/LOS conversion anomaly, or stale base-rate schedule causing a higher-severity DRG (MCC/CC) to price below a lower-severity tier."
    if evidence.get("charge_inflation_flag"):
        return "Elevated chargemaster markup relative to negotiated case rate; verify whether percent-of-charges terms or outlier stop-loss clauses inflate allowed amounts."
    methodology = str(evidence.get("methodology") or "case_rate")
    dev_pct = float(evidence.get("deviation_pct") or 0.0)
    if methodology in {"per_diem", "percent_of_charges"} and (evidence.get("iqr_flag") or evidence.get("iso_flag")):
        return f"Rate normalized from '{methodology}'; deviation may reflect actual length-of-stay or chargemaster differences versus standard GMLOS assumptions."
    if evidence.get("iqr_flag") and dev_pct > 50:
        return "High commercial markup above peer median and Medicare baseline; investigate market leverage, specialty service carve-outs, teaching/case-mix premium, or contract upload error."
    if evidence.get("iqr_flag") and dev_pct < -40:
        return "Materially below peer median; verify whether rate reflects a partial/professional-only component, misclassified outpatient stay, or data truncation."
    if evidence.get("iso_flag") and not evidence.get("iqr_flag"):
        return "Borderline multivariate score flagged solely by Isolation Forest; lower review priority than IQR-confirmed outliers."
    return "Within expected comparable peer range; no audit escalation recommended."


class ExplanationProvider(ABC):
    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return short identifier of the active explanation provider."""

    @abstractmethod
    def generate(self, evidence: Dict[str, Any]) -> Dict[str, Any]:
        """Generate structured explanation strictly from computed evidence."""


class DeterministicExplanationProvider(ExplanationProvider):
    @property
    def provider_name(self) -> str:
        return "deterministic_evidence_engine"

    def generate(self, evidence: Dict[str, Any]) -> Dict[str, Any]:
        currency = str(evidence.get("currency", "USD"))
        rate = float(evidence["negotiated_rate"])
        median = evidence.get("benchmark_median")
        dev_pct = evidence.get("deviation_pct")
        q1 = evidence.get("q1_rate")
        q3 = evidence.get("q3_rate")
        iqr = evidence.get("iqr")
        lower = evidence.get("lower_bound")
        upper = evidence.get("upper_bound")
        iqr_flag = bool(evidence.get("iqr_flag"))
        iqr_dir = evidence.get("iqr_direction")
        iso_flag = bool(evidence.get("iso_flag"))
        iso_score = evidence.get("iso_score")
        group_size = int(evidence.get("group_size", 0))
        comparability = str(evidence.get("comparability_status", "comparable"))
        algo = str(evidence.get("detection_algorithm", "none"))
        is_synthetic = bool(evidence.get("is_synthetic", False))

        ghost_flag = bool(evidence.get("ghost_rate_flag"))
        mixup_flag = bool(evidence.get("code_mixup_flag"))
        sev_inv_flag = bool(evidence.get("severity_inversion_flag"))
        sev_inv_note = evidence.get("severity_inversion_note")
        charge_inf_flag = bool(evidence.get("charge_inflation_flag"))
        charge_ratio = evidence.get("charge_to_allowed_ratio")
        pct_medicare = evidence.get("pct_of_medicare")
        medicare_exp = evidence.get("medicare_expected_rate")
        methodology = str(evidence.get("methodology") or "case_rate")
        norm_formula = evidence.get("normalization_formula")

        limitations: List[str] = []
        if ghost_flag:
            limitations.append(
                f"Flagged as ghost/sentinel placeholder rate ({evidence.get('ghost_rate_reason')}); excluded from benchmark medians."
            )
        if mixup_flag:
            limitations.append(
                "APR-DRG code mix-up detected; excluded from MS-DRG peer medians and statistical tests."
            )
        if methodology in {"per_diem", "percent_of_charges"} and norm_formula:
            limitations.append(f"Rate converted to $/case using: {norm_formula}.")
        if comparability != "comparable" and not ghost_flag and not mixup_flag:
            limitations.append(
                f"Insufficient comparable peer records ({group_size} found). Statistical flagging was withheld."
            )
        elif comparability == "comparable" and group_size < 6:
            limitations.append(
                f"Small comparable peer group (n={group_size}); quartiles and Isolation Forest scores may be sensitive to individual records."
            )
        if iqr is not None and iqr == 0:
            limitations.append(
                "Interquartile range (IQR) is zero because most comparable peers reported identical negotiated rates."
            )
        limitations.append(
            "Comparison is restricted to matching code, payer, billing class, service setting, and currency. Unobserved contractual factors (e.g., stop-loss provisions, volume rebates, trauma acuity) are not in MRF files."
        )
        if is_synthetic:
            limitations.append(
                "Synthetic demonstration record — values do not represent actual hospital charges."
            )

        reasons: List[str] = []
        if ghost_flag:
            why_flagged = (
                f"Ghost/placeholder rate detected ({evidence.get('ghost_rate_reason')}): "
                f"{_fmt_money(rate, currency)} appears to be a sentinel value."
            )
            summary = f"{_fmt_money(rate, currency)} — excluded ghost/sentinel placeholder rate."
        elif mixup_flag:
            why_flagged = "Code-type mismatch: APR-DRG code detected in an MS-DRG benchmarking workflow."
            summary = f"{_fmt_money(rate, currency)} — APR-DRG vs MS-DRG mix-up flagged for cleanup."
        else:
            if sev_inv_flag and sev_inv_note:
                reasons.append(f"Severity inversion: {sev_inv_note}")
            if charge_inf_flag and charge_ratio is not None:
                reasons.append(
                    f"Charge inflation: gross charge is {charge_ratio:.1f}× the normalized negotiated case rate."
                )
            if comparability == "comparable":
                if iqr_flag:
                    if iqr_dir == "high":
                        reasons.append(
                            f"IQR test: {_fmt_money(rate, currency)} exceeds upper bound ({_fmt_money(upper, currency)})."
                        )
                    elif iqr_dir == "low":
                        reasons.append(
                            f"IQR test: {_fmt_money(rate, currency)} is below lower bound ({_fmt_money(lower, currency)})."
                        )
                    else:
                        reasons.append(
                            f"IQR test: {_fmt_money(rate, currency)} deviates from constant peer rate ({_fmt_money(median, currency)}, IQR = 0)."
                        )
                if iso_flag:
                    score_str = f"{iso_score:.4f}" if iso_score is not None else "N/A"
                    reasons.append(
                        f"Isolation Forest flagged record (score: {score_str}; lower = more anomalous)."
                    )

            direction_word = "above" if (dev_pct or 0) >= 0 else "below"
            abs_dev = abs(dev_pct or 0.0)
            medicare_ctx = (
                f" ({pct_medicare:.0f}% of est. Medicare {_fmt_money(medicare_exp, currency)})"
                if pct_medicare is not None and medicare_exp is not None
                else ""
            )

            if reasons:
                why_flagged = " ".join(reasons)
                summary = (
                    f"{_fmt_money(rate, currency)} is {abs_dev:.1f}% {direction_word} peer median "
                    f"({_fmt_money(median, currency)}){medicare_ctx}."
                    if median is not None
                    else f"{_fmt_money(rate, currency)}{medicare_ctx} triggered structural payment check."
                )
            elif comparability != "comparable":
                why_flagged = f"Not statistically flagged: only {group_size} comparable peer record(s) found."
                summary = f"{_fmt_money(rate, currency)}{medicare_ctx} — insufficient peers for IQR/IF."
            else:
                why_flagged = (
                    f"Within peer IQR bounds ({_fmt_money(lower, currency)} to {_fmt_money(upper, currency)}) "
                    "and not isolated by Isolation Forest."
                )
                summary = (
                    f"{_fmt_money(rate, currency)} is within normal comparable range "
                    f"({abs_dev:.1f}% {direction_word} median {_fmt_money(median, currency)}){medicare_ctx}."
                )

        root_cause = _build_root_cause_hypothesis(evidence)

        return {
            "provider": self.provider_name,
            "summary": summary,
            "why_flagged": why_flagged,
            "root_cause_hypothesis": root_cause,
            "actual_price": round(rate, 2),
            "currency": currency,
            "comparable_median": round(median, 2) if median is not None else None,
            "deviation_pct": round(dev_pct, 2) if dev_pct is not None else None,
            "medicare_expected_rate": round(medicare_exp, 2) if medicare_exp is not None else None,
            "pct_of_medicare": round(pct_medicare, 2) if pct_medicare is not None else None,
            "q1": round(q1, 2) if q1 is not None else None,
            "q3": round(q3, 2) if q3 is not None else None,
            "iqr": round(iqr, 2) if iqr is not None else None,
            "lower_bound": round(lower, 2) if lower is not None else None,
            "upper_bound": round(upper, 2) if upper is not None else None,
            "iqr_flag": iqr_flag,
            "iqr_direction": iqr_dir,
            "isolation_forest_flag": iso_flag,
            "isolation_forest_score": round(iso_score, 4) if iso_score is not None else None,
            "severity_inversion_flag": sev_inv_flag,
            "charge_inflation_flag": charge_inf_flag,
            "ghost_rate_flag": ghost_flag,
            "code_mixup_flag": mixup_flag,
            "algorithm_responsible": algo,
            "comparable_group_size": group_size,
            "comparability_limitations": limitations,
            "audit_notice": AUDIT_NOTICE,
        }


class OptionalLLMExplanationProvider(ExplanationProvider):
    def __init__(self) -> None:
        self._fallback = DeterministicExplanationProvider()

    @property
    def provider_name(self) -> str:
        if LLM_ENABLED and LLM_API_KEY and LLM_PROVIDER:
            return f"llm_adapter:{LLM_PROVIDER}:{LLM_MODEL or 'default'}"
        return self._fallback.provider_name

    def generate(self, evidence: Dict[str, Any]) -> Dict[str, Any]:
        base = self._fallback.generate(evidence)
        if not (LLM_ENABLED and LLM_API_KEY and LLM_PROVIDER):
            return base
        base["comparability_limitations"].append(
            "Optional LLM provider configured; deterministic fallback active until SDK adapter is connected."
        )
        return base


def get_explanation_provider() -> ExplanationProvider:
    if LLM_ENABLED and LLM_API_KEY:
        return OptionalLLMExplanationProvider()
    return DeterministicExplanationProvider()

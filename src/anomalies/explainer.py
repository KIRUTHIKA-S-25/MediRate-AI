"""Deterministic plain-English explainability & root-cause generator for DRG anomaly leads."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

LEAD_DISCLAIMER = "Investigation lead only — rate variation does not establish overpayment."


class AnomalyExplanation(BaseModel):
    """Structured audit narrative attached to every row in fact_anomalies."""

    explanation_text: str
    root_cause_hypothesis: str
    disclaimer: str = LEAD_DISCLAIMER


def _fmt_money(val: float | None) -> str:
    if val is None:
        return "N/A"
    return f"${val:,.0f}"


def _fmt_medicare_clause(pct_of_medicare: float | None) -> str:
    if pct_of_medicare is None or pct_of_medicare <= 0:
        return "without an active Medicare benchmark"
    return f"({pct_of_medicare / 100.0:.2f}x Medicare, {pct_of_medicare:.0f}% of Medicare)"


def _categorize_root_cause(ctx: dict[str, Any]) -> str:
    atype = str(ctx.get("anomaly_type") or "")
    cmethod = str(ctx.get("conversion_method") or "")

    if atype == "DRG_SEVERITY_INVERSION":
        return "Contract/fee-schedule inversion across DRG severity tiers"
    if atype in {"PAID_CONTRACTED_DIVERGENCE", "STOP_LOSS_DISPERSION"}:
        return "Outlier/carve-out payment dispersion in 2026 claims"
    if atype in {"NEGOTIATED_EXCEEDS_GROSS", "CASH_EXCEEDS_COMMERCIAL_MEDIAN"}:
        return "Price hierarchy inversion (negotiated or cash rate above reference ceiling)"
    if atype == "CHARGE_COST_DISCONNECT" or (
        cmethod == "PCT_OF_CHARGES" and atype in {"PEER_RATE_OUTLIER_HIGH", "ML_MULTIVARIATE_OUTLIER"}
    ):
        return "Percent-of-charge contract + inflated chargemaster"
    if cmethod == "PER_DIEM_X_GMLOS" and atype in {
        "PEER_RATE_OUTLIER_HIGH",
        "PEER_RATE_OUTLIER_LOW",
        "ML_MULTIVARIATE_OUTLIER",
    }:
        return "Legacy per-diem × GMLOS distortion"
    if atype == "PEER_RATE_OUTLIER_LOW":
        return "Potentially understated base rate, partial-stay carve-out, or MRF unit ambiguity"
    return "High commercial contracted multiple relative to wage-adjusted peers"


def build_anomaly_explanation(ctx: dict[str, Any]) -> AnomalyExplanation:
    """
    Generate a 2-sentence plain-English explanation, root-cause hypothesis,
    and mandatory lead disclaimer for a detected anomaly.
    """
    anon_id = str(ctx.get("hospital_anon_id") or "Hospital")
    ms_drg = str(ctx.get("ms_drg") or "")
    payer = str(ctx.get("payer_name") or "Payer")
    atype = str(ctx.get("anomaly_type") or "")
    rate = ctx.get("normalized_case_rate")
    wage_adj = ctx.get("wage_adjusted_rate")
    peer_med = ctx.get("wage_adjusted_peer_median")
    pct_mc = ctx.get("pct_of_medicare")
    cmethod = str(ctx.get("conversion_method") or "CASH_PRICE")
    robust_z = ctx.get("peer_robust_z")
    ml_score = ctx.get("ml_anomaly_score")
    boosted = bool(ctx.get("confidence_boosted"))

    mc_clause = _fmt_medicare_clause(pct_mc)
    ml_clause = (
        f" Multivariate IsolationForest confirmed this pattern (ML score {ml_score:.1f}/100)."
        if boosted and ml_score is not None
        else ""
    )

    if atype == "PEER_RATE_OUTLIER_HIGH":
        s1 = (
            f"{anon_id} reports a normalized {payer} rate of {_fmt_money(rate)} for MS-DRG {ms_drg} "
            f"via {cmethod} {mc_clause}, compared with a wage-adjusted peer median of {_fmt_money(peer_med)}."
        )
        s2 = (
            f"Its wage-adjusted rate of {_fmt_money(wage_adj)} sits at a robust z-score of "
            f"{robust_z:+.2f} above comparable peers.{ml_clause}"
        )
    elif atype == "PEER_RATE_OUTLIER_LOW":
        s1 = (
            f"{anon_id} reports a normalized {payer} rate of {_fmt_money(rate)} for MS-DRG {ms_drg} "
            f"via {cmethod} {mc_clause}, sharply below the wage-adjusted peer median of {_fmt_money(peer_med)}."
        )
        s2 = (
            f"The wage-adjusted value of {_fmt_money(wage_adj)} registers a robust z-score of "
            f"{robust_z:+.2f}, warranting verification for misclassified units or stop-loss carve-outs.{ml_clause}"
        )
    elif atype == "DRG_SEVERITY_INVERSION":
        lower_drg = ctx.get("inverted_against_drg") or "lower-tier DRG"
        lower_rate = ctx.get("inverted_against_rate")
        s1 = (
            f"At {anon_id} under {payer}, higher-severity MS-DRG {ms_drg} is priced at {_fmt_money(rate)} "
            f"({cmethod}) {mc_clause}, which is lower than less-severe MS-DRG {lower_drg} at {_fmt_money(lower_rate)}."
        )
        s2 = (
            f"Clinical severity tiers should price monotonically upward (MCC > CC > Without CC/MCC) relative to "
            f"the peer median of {_fmt_money(peer_med)}.{ml_clause}"
        )
    elif atype == "NEGOTIATED_EXCEEDS_GROSS":
        gross = ctx.get("gross_charge")
        s1 = (
            f"{anon_id} lists a {payer} negotiated rate of {_fmt_money(rate)} ({cmethod}) for MS-DRG {ms_drg} "
            f"{mc_clause}, exceeding the hospital's own gross chargemaster price of {_fmt_money(gross)}."
        )
        s2 = (
            f"Contracted allowed rates above undiscounted list charges against a peer median of {_fmt_money(peer_med)} "
            f"typically indicate a methodology or gross-charge mapping defect.{ml_clause}"
        )
    elif atype == "CASH_EXCEEDS_COMMERCIAL_MEDIAN":
        comm_med = ctx.get("hospital_commercial_median")
        s1 = (
            f"{anon_id} posts a discounted cash price of {_fmt_money(rate)} for MS-DRG {ms_drg} {mc_clause}, "
            f"which exceeds the hospital's median commercial negotiated rate of {_fmt_money(comm_med)}."
        )
        s2 = (
            f"Self-pay cash prices higher than commercial contracted rates (peer median {_fmt_money(peer_med)}) "
            f"create financial exposure for uninsured patients and signal pricing inconsistency.{ml_clause}"
        )
    elif atype == "CHARGE_COST_DISCONNECT":
        gross = ctx.get("gross_charge")
        peer_gross = ctx.get("peer_median_gross_charge")
        markup = ctx.get("markup_over_cost")
        markup_str = f"{markup:.2f}x estimated cost" if markup is not None else "elevated CCR markup"
        s1 = (
            f"{anon_id} carries a gross charge of {_fmt_money(gross)} for MS-DRG {ms_drg}—more than 4x the peer "
            f"gross median of {_fmt_money(peer_gross)}—alongside a {payer} rate of {_fmt_money(rate)} ({cmethod}) {mc_clause}."
        )
        s2 = (
            f"Combined with an abnormal {markup_str} against a wage-adjusted peer median of {_fmt_money(peer_med)}, "
            f"chargemaster inflation may directly amplify percent-of-charge reimbursements.{ml_clause}"
        )
    elif atype in {"PAID_CONTRACTED_DIVERGENCE", "STOP_LOSS_DISPERSION"}:
        med_allowed = ctx.get("median_allowed_amount")
        p10 = ctx.get("allowed_p10")
        p90 = ctx.get("allowed_p90")
        claims = ctx.get("claim_count")
        s1 = (
            f"{anon_id} contracted {payer} at {_fmt_money(rate)} ({cmethod}) for MS-DRG {ms_drg} {mc_clause}, "
            f"whereas 2026 actual claims (n={claims}) show a median allowed amount of {_fmt_money(med_allowed)}."
        )
        s2 = (
            f"With 2026 allowed amounts spanning {_fmt_money(p10)} (P10) to {_fmt_money(p90)} (P90) against a "
            f"peer median of {_fmt_money(peer_med)}, actual adjudication diverges sharply from the stated schedule.{ml_clause}"
        )
    else:  # ML_MULTIVARIATE_OUTLIER
        s1 = (
            f"{anon_id} shows an unusual multivariate pricing profile for {payer} on MS-DRG {ms_drg} at "
            f"{_fmt_money(rate)} ({cmethod}) {mc_clause} versus a wage-adjusted peer median of {_fmt_money(peer_med)}."
        )
        s2 = (
            f"IsolationForest scored this combination of Medicare multiple, peer z-score, payer spread, and "
            f"cost markup as an outlier (ML score {ml_score or 0.0:.1f}/100)."
        )

    return AnomalyExplanation(
        explanation_text=f"{s1} {s2}",
        root_cause_hypothesis=_categorize_root_cause(ctx),
        disclaimer=LEAD_DISCLAIMER,
    )

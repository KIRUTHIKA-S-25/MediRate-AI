"""Privacy-safe DuckDB data access and anonymized report exporter for the Streamlit dashboard.

Every query in this module targets anonymized v_public_* views exclusively and never
reads real hospital names or CMS Certification Numbers (CCNs).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import polars as pl

from config.settings import PROJECT_ROOT
from src.anomalies.explainer import LEAD_DISCLAIMER
from src.db.schema import get_connection, initialize_database


def _query_pl(conn: Any, sql: str, params: list[Any] | None = None) -> pl.DataFrame:
    rel = conn.execute(sql, params or [])
    if hasattr(rel, "to_arrow_table"):
        arrow_tbl = rel.to_arrow_table()
    elif hasattr(rel, "fetch_arrow_table"):
        arrow_tbl = rel.fetch_arrow_table()
    else:
        arrow_tbl = rel.arrow()
    return pl.from_arrow(arrow_tbl)


def get_executive_kpis(db_path: Path | str | None = None) -> dict[str, Any]:
    """Compute top-level KPI metrics from v_public_* views."""
    initialize_database(db_path)
    conn = get_connection(db_path, read_only=True)
    try:
        hospitals_analyzed = conn.execute(
            "SELECT COUNT(DISTINCT hospital_anon_id) FROM v_public_hospitals"
        ).fetchone()[0]
        score_row = conn.execute(
            """
            SELECT
                COALESCE(SUM(total_drg_rows), 0),
                COALESCE(SUM(valid_rows), 0),
                COALESCE(SUM(quarantined_rows), 0),
                COALESCE(SUM(rows_with_2026_allowed), 0)
            FROM v_public_data_quality_scorecard
            """
        ).fetchone()
        normalized_rows = conn.execute(
            "SELECT COUNT(*) FROM v_public_drg_rates"
        ).fetchone()[0]
        parsed_hospitals = conn.execute(
            "SELECT COUNT(DISTINCT hospital_anon_id) FROM v_public_data_quality_scorecard"
        ).fetchone()[0]
        anom_row = conn.execute(
            """
            SELECT
                COUNT(*),
                SUM(CASE WHEN severity_tier = 'High' THEN 1 ELSE 0 END)
            FROM v_public_anomalies
            """
        ).fetchone()
        med_pct_mc = conn.execute(
            """
            SELECT MEDIAN(pct_of_medicare)
            FROM v_public_drg_benchmarks
            WHERE rate_category = 'commercial' AND pct_of_medicare IS NOT NULL
            """
        ).fetchone()[0]
    finally:
        conn.close()

    total_ingested = int(score_row[0] or 0)
    valid_stage1 = int(score_row[1] or 0)
    total_quarantined = int(score_row[2] or 0)
    rows_2026 = int(score_row[3] or 0)
    normalized_count = int(normalized_rows or 0)
    stage1_rejected = max(0, total_ingested - valid_stage1)
    stage2_unconvertible = max(0, valid_stage1 - normalized_count)

    return {
        "hospitals_analyzed": int(hospitals_analyzed or 0),
        "hospitals_with_mrf": int(parsed_hospitals or 0),
        "drg_rows_ingested": total_ingested,
        "valid_rows": valid_stage1,
        "stage1_rejected_rows": stage1_rejected,
        "normalized_rows": normalized_count,
        "stage2_unconvertible_rows": stage2_unconvertible,
        "quarantined_rows": total_quarantined,
        "rows_with_2026_allowed": rows_2026,
        "anomalies_flagged": int(anom_row[0] or 0),
        "high_priority_anomalies": int(anom_row[1] or 0),
        "median_pct_of_medicare": round(float(med_pct_mc), 1) if med_pct_mc is not None else None,
    }


def get_top_drg_landscape(db_path: Path | str | None = None) -> pl.DataFrame:
    """Return spend-weighted and benchmark-summarized Top MS-DRG landscape."""
    initialize_database(db_path)
    conn = get_connection(db_path, read_only=True)
    try:
        return _query_pl(
            conn,
            """
            WITH mc_spend AS (
                SELECT
                    ms_drg,
                    MAX(drg_description) AS drg_description,
                    SUM(COALESCE(discharges, 0)) AS medicare_discharges,
                    SUM(COALESCE(discharges, 0) * COALESCE(avg_medicare_payments, 0)) AS medicare_total_spend
                FROM v_public_medicare_peer_drg
                GROUP BY ms_drg
            ),
            bm_agg AS (
                SELECT
                    ms_drg,
                    MAX(drg_description) AS drg_description,
                    MAX(severity_family) AS severity_family,
                    MAX(severity_tier) AS severity_tier,
                    COUNT(*) AS benchmark_count,
                    MEDIAN(normalized_dollars_per_case) AS median_commercial_rate,
                    MEDIAN(wage_adj_dollars) AS median_wage_adj_rate,
                    MEDIAN(pct_of_medicare) AS median_pct_of_medicare
                FROM v_public_drg_benchmarks
                WHERE rate_category = 'commercial'
                GROUP BY ms_drg
            ),
            anom_agg AS (
                SELECT
                    ms_drg,
                    COUNT(*) AS anomaly_count,
                    SUM(COALESCE(exposure_vs_peer_median, 0)) AS total_exposure_vs_peer
                FROM v_public_anomalies
                GROUP BY ms_drg
            )
            SELECT
                COALESCE(bm.ms_drg, mc.ms_drg) AS ms_drg,
                COALESCE(bm.drg_description, mc.drg_description, 'MS-DRG ' || COALESCE(bm.ms_drg, mc.ms_drg)) AS drg_description,
                bm.severity_family,
                bm.severity_tier,
                COALESCE(mc.medicare_discharges, 0) AS medicare_discharges,
                COALESCE(mc.medicare_total_spend, bm.benchmark_count * COALESCE(bm.median_commercial_rate, 0), 0.0) AS spend_weight,
                COALESCE(bm.benchmark_count, 0) AS benchmark_count,
                ROUND(bm.median_commercial_rate, 2) AS median_commercial_rate,
                ROUND(bm.median_wage_adj_rate, 2) AS median_wage_adj_rate,
                ROUND(bm.median_pct_of_medicare, 1) AS median_pct_of_medicare,
                COALESCE(an.anomaly_count, 0) AS anomaly_count,
                ROUND(COALESCE(an.total_exposure_vs_peer, 0.0), 2) AS total_exposure_vs_peer
            FROM bm_agg bm
            FULL OUTER JOIN mc_spend mc ON bm.ms_drg = mc.ms_drg
            LEFT JOIN anom_agg an ON COALESCE(bm.ms_drg, mc.ms_drg) = an.ms_drg
            ORDER BY spend_weight DESC, anomaly_count DESC, ms_drg ASC
            """,
        )
    finally:
        conn.close()


def get_hospital_drg_heatmap(
    db_path: Path | str | None = None,
    top_n_drgs: int = 12,
) -> pl.DataFrame:
    """Return anonymized hospital_anon_id x MS-DRG % of Medicare matrix."""
    initialize_database(db_path)
    conn = get_connection(db_path, read_only=True)
    try:
        return _query_pl(
            conn,
            """
            WITH top_drgs AS (
                SELECT ms_drg
                FROM v_public_drg_benchmarks
                WHERE rate_category = 'commercial'
                GROUP BY ms_drg
                ORDER BY COUNT(*) DESC, ms_drg ASC
                LIMIT ?
            )
            SELECT
                b.hospital_anon_id,
                b.state,
                b.ms_drg,
                COALESCE(b.drg_description, 'MS-DRG ' || b.ms_drg) AS drg_description,
                ROUND(MEDIAN(b.pct_of_medicare), 1) AS median_pct_of_medicare,
                ROUND(MEDIAN(b.wage_adj_dollars), 2) AS median_wage_adj_dollars
            FROM v_public_drg_benchmarks b
            INNER JOIN top_drgs t ON b.ms_drg = t.ms_drg
            WHERE b.rate_category = 'commercial'
              AND b.pct_of_medicare IS NOT NULL
            GROUP BY b.hospital_anon_id, b.state, b.ms_drg, b.drg_description
            ORDER BY b.hospital_anon_id ASC, b.ms_drg ASC
            """,
            [top_n_drgs],
        )
    finally:
        conn.close()


def get_anomaly_explorer_rows(
    db_path: Path | str | None = None,
    *,
    ms_drg: str | None = None,
    peer_group_key: str | None = None,
    anomaly_type: str | None = None,
    conversion_method: str | None = None,
    min_severity: float = 0.0,
) -> pl.DataFrame:
    """Fetch filtered anomalies joined with normalization math and benchmark context via v_public_*."""
    initialize_database(db_path)
    clauses = ["a.severity_score >= ?"]
    params: list[Any] = [min_severity]

    if ms_drg and ms_drg != "All":
        clauses.append("a.ms_drg = ?")
        params.append(ms_drg)
    if peer_group_key and peer_group_key != "All":
        clauses.append("b.peer_group_key = ?")
        params.append(peer_group_key)
    if anomaly_type and anomaly_type != "All":
        clauses.append("a.anomaly_type = ?")
        params.append(anomaly_type)
    if conversion_method and conversion_method != "All":
        clauses.append("COALESCE(r.conversion_method, 'CASH_PRICE') = ?")
        params.append(conversion_method)

    where_sql = " AND ".join(clauses)
    conn = get_connection(db_path, read_only=True)
    try:
        return _query_pl(
            conn,
            f"""
            SELECT
                a.anomaly_id,
                a.rate_id,
                a.hospital_anon_id,
                a.state,
                a.hospital_type,
                a.teaching_status,
                a.ms_drg,
                a.drg_description,
                a.payer_name,
                a.rate_category,
                a.anomaly_type,
                a.detection_method,
                a.severity_tier,
                a.severity_score,
                a.ml_anomaly_score,
                a.confidence_boosted,
                a.exposure_vs_peer_median,
                a.exposure_vs_medicare,
                a.explanation_text,
                a.root_cause_hypothesis,
                a.disclaimer,
                b.peer_group_key,
                b.peer_group_size,
                b.normalized_dollars_per_case,
                b.wage_adj_dollars,
                b.wage_adjusted_peer_median,
                b.wage_adjusted_peer_p25,
                b.wage_adjusted_peer_p75,
                b.medicare_expected_payment,
                b.medicare_benchmark_source,
                b.pct_of_medicare,
                b.peer_robust_z,
                COALESCE(r.conversion_method, 'CASH_PRICE') AS conversion_method,
                r.conversion_multiplier,
                r.conversion_formula,
                r.assumption_note,
                r.sensitivity_low_rate,
                r.sensitivity_high_rate
            FROM v_public_anomalies a
            LEFT JOIN v_public_drg_benchmarks b ON a.benchmark_id = b.benchmark_id
            LEFT JOIN v_public_drg_rates r ON a.rate_id = r.rate_id
            WHERE {where_sql}
            ORDER BY a.severity_score DESC, COALESCE(a.exposure_vs_peer_median, 0) DESC
            """,
            params,
        )
    finally:
        conn.close()


def get_peer_distribution_for_anomaly(
    db_path: Path | str | None,
    *,
    peer_group_key: str,
    ms_drg: str,
    rate_category: str = "commercial",
) -> pl.DataFrame:
    """Fetch anonymized peer distribution points for a given (peer_group_key, ms_drg, rate_category)."""
    initialize_database(db_path)
    conn = get_connection(db_path, read_only=True)
    try:
        return _query_pl(
            conn,
            """
            SELECT
                hospital_anon_id,
                payer_name,
                normalized_dollars_per_case,
                wage_adj_dollars,
                medicare_expected_payment,
                pct_of_medicare,
                wage_adjusted_peer_median
            FROM v_public_drg_benchmarks
            WHERE peer_group_key = ?
              AND ms_drg = ?
              AND rate_category = ?
            ORDER BY wage_adj_dollars ASC
            """,
            [peer_group_key, ms_drg, rate_category],
        )
    finally:
        conn.close()


def get_severity_ladder_data(db_path: Path | str | None = None) -> pl.DataFrame:
    """Fetch DRG severity family ladder rates + inversion flags from v_public_* views."""
    initialize_database(db_path)
    conn = get_connection(db_path, read_only=True)
    try:
        return _query_pl(
            conn,
            """
            WITH inv_rates AS (
                SELECT DISTINCT rate_id
                FROM v_public_anomalies
                WHERE anomaly_type = 'DRG_SEVERITY_INVERSION'
            )
            SELECT
                r.rate_id,
                r.hospital_anon_id,
                r.state,
                r.ms_drg,
                r.severity_family,
                r.severity_tier,
                r.payer_name,
                COALESCE(r.plan_name, '') AS plan_name,
                r.normalized_dollars_per_case,
                r.conversion_method,
                CASE WHEN i.rate_id IS NOT NULL THEN TRUE ELSE FALSE END AS is_inverted
            FROM v_public_drg_rates r
            LEFT JOIN inv_rates i ON r.rate_id = i.rate_id
            WHERE r.severity_family IS NOT NULL
              AND r.severity_tier IN ('Without CC/MCC', 'CC', 'MCC', 'no CC/MCC')
            ORDER BY r.severity_family, r.hospital_anon_id, r.payer_name, r.ms_drg
            """,
        )
    finally:
        conn.close()


def get_2026_paid_vs_contracted(db_path: Path | str | None = None) -> pl.DataFrame:
    """Fetch 2026 actual allowed amounts (p10/median/p90) vs. contracted $/case rates."""
    initialize_database(db_path)
    conn = get_connection(db_path, read_only=True)
    try:
        return _query_pl(
            conn,
            """
            SELECT
                r.rate_id,
                r.hospital_anon_id,
                r.state,
                r.ms_drg,
                r.drg_description,
                r.payer_name,
                r.conversion_method,
                r.normalized_dollars_per_case,
                r.allowed_p10,
                r.median_allowed_amount,
                r.allowed_p90,
                r.claim_count,
                CASE
                    WHEN r.normalized_dollars_per_case > 0 AND r.median_allowed_amount IS NOT NULL
                    THEN ROUND(((r.median_allowed_amount - r.normalized_dollars_per_case) / r.normalized_dollars_per_case) * 100.0, 2)
                    ELSE NULL
                END AS paid_vs_contracted_diff_pct
            FROM v_public_drg_rates r
            WHERE r.median_allowed_amount IS NOT NULL
            ORDER BY COALESCE(r.claim_count, 0) DESC, r.hospital_anon_id, r.ms_drg
            """,
        )
    finally:
        conn.close()


def get_quality_scorecard_and_mix(
    db_path: Path | str | None = None,
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """Fetch per-hospital quality scorecard, streaming ingestion stats, and payment method mix."""
    initialize_database(db_path)
    conn = get_connection(db_path, read_only=True)
    try:
        scorecard = _query_pl(
            conn,
            """
            SELECT *
            FROM v_public_data_quality_scorecard
            ORDER BY hospital_anon_id ASC
            """,
        )
        ingestion_stats = _query_pl(
            conn,
            """
            SELECT *
            FROM v_public_ingestion_stats
            ORDER BY hospital_anon_id ASC, schema_version ASC
            """,
        )
        payment_mix = _query_pl(
            conn,
            """
            SELECT
                hospital_anon_id,
                conversion_method,
                COUNT(*) AS rate_count
            FROM v_public_drg_rates
            GROUP BY hospital_anon_id, conversion_method
            ORDER BY hospital_anon_id ASC, conversion_method ASC
            """,
        )
        return scorecard, ingestion_stats, payment_mix
    finally:
        conn.close()


def export_anonymized_findings(
    db_path: Path | str | None = None,
    *,
    reports_dir: Path | None = None,
    top_n: int = 50,
) -> tuple[Path, Path]:
    """Export anonymized top anomalies CSV and investigation_leads.md strictly from v_public_* views."""
    out_dir = reports_dir or (PROJECT_ROOT / "reports")
    out_dir.mkdir(parents=True, exist_ok=True)

    kpis = get_executive_kpis(db_path)
    top_drgs = get_top_drg_landscape(db_path)
    anomalies_df = get_anomaly_explorer_rows(db_path).head(top_n)

    csv_path = out_dir / "top_anomalies.csv"
    anomalies_df.write_csv(csv_path)

    md_path = out_dir / "investigation_leads.md"
    drg_lines: list[str] = []
    for row in top_drgs.head(15).to_dicts():
        med_mc = f"{row['median_pct_of_medicare']:.1f}%" if row["median_pct_of_medicare"] is not None else "N/A"
        med_rate = f"${row['median_commercial_rate']:,.0f}" if row["median_commercial_rate"] is not None else "N/A"
        drg_lines.append(
            f"| `{row['ms_drg']}` | {row['drg_description']} | {med_rate} | {med_mc} | "
            f"{row['anomaly_count']} | ${row['total_exposure_vs_peer']:,.0f} |"
        )

    lead_lines: list[str] = []
    for idx, row in enumerate(anomalies_df.head(15).to_dicts(), start=1):
        rate_str = f"${row['normalized_dollars_per_case']:,.0f}" if row.get("normalized_dollars_per_case") is not None else "N/A"
        peer_str = f"${row['wage_adjusted_peer_median']:,.0f}" if row.get("wage_adjusted_peer_median") is not None else "N/A"
        mc_str = f"{row['pct_of_medicare']:.0f}%" if row.get("pct_of_medicare") is not None else "N/A"
        ml_str = f"{row['ml_anomaly_score']:.1f}/100" if row.get("ml_anomaly_score") is not None else "N/A"
        lead_lines.append(
            f"### {idx}. `{row['hospital_anon_id']}` — MS-DRG `{row['ms_drg']}` ({row['payer_name']})\n"
            f"- **Anomaly Type:** `{row['anomaly_type']}` | **Tier:** `{row['severity_tier']}` (`{row['severity_score']}`) | **ML Score:** `{ml_str}` | **Boosted:** `{row['confidence_boosted']}`\n"
            f"- **Normalized Rate:** {rate_str} (`{row['conversion_method']}`) | **Wage-Adj Peer Median:** {peer_str} | **% Medicare:** {mc_str}\n"
            f"- **Auditor Explanation:** {row['explanation_text']}\n"
            f"- **Root-Cause Hypothesis:** {row['root_cause_hypothesis']}\n"
            f"- **Disclaimer:** *{row['disclaimer'] or LEAD_DISCLAIMER}*\n"
        )

    md_text = f"""# MediRate AI — Anonymized MS-DRG Investigation Leads

> **{LEAD_DISCLAIMER}**
> All hospital identifiers below are masked using anonymized peer IDs (`HOSP_001`, ...). Zero real hospital names or CCNs are included.

## 1. Executive Summary

- **Hospitals in CMS Reference Cohort:** {kpis['hospitals_analyzed']} ({kpis['hospitals_with_mrf']} with ingested MRFs)
- **Total Raw DRG Rows Ingested:** {kpis['drg_rows_ingested']:,}
- **Stage 1 Quality Gate:** {kpis['valid_rows']:,} passed ({kpis['stage1_rejected_rows']:,} rejected for ghost/APR-DRG/missing-field rules)
- **Stage 2 `$/Case` Normalization:** {kpis['normalized_rows']:,} normalized ({kpis['stage2_unconvertible_rows']:,} unconvertible quarantined)
- **Total Quarantined (Stage 1 + Stage 2):** {kpis['quarantined_rows']:,} (`{kpis['normalized_rows']:,} normalized + {kpis['quarantined_rows']:,} quarantined = {kpis['drg_rows_ingested']:,} raw`)
- **2026 Actual Allowed Rows Populated:** {kpis['rows_with_2026_allowed']:,}
- **Anomalies Flagged:** {kpis['anomalies_flagged']} ({kpis['high_priority_anomalies']} High severity)
- **Median Commercial % of Medicare:** {f"{kpis['median_pct_of_medicare']:.1f}%" if kpis['median_pct_of_medicare'] is not None else "N/A"}

## 2. Top MS-DRG Landscape

| MS-DRG | Description | Median Commercial Rate | Median % of Medicare | Flags | Exposure vs. Peer Median |
|---|---|---:|---:|---:|---:|
{chr(10).join(drg_lines) if drg_lines else "| — | No benchmarked MS-DRGs available | — | — | 0 | $0 |"}

## 3. Top Anonymized Investigation Leads

{chr(10).join(lead_lines) if lead_lines else "_No anomaly leads currently flagged in database._"}
"""
    md_path.write_text(md_text, encoding="utf-8")
    return md_path, csv_path

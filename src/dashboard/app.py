"""Multi-page Streamlit + Plotly audit dashboard querying anonymized DuckDB v_public_* views."""

from __future__ import annotations

from pathlib import Path
import plotly.express as px
import plotly.graph_objects as go
import polars as pl
import streamlit as st

from config.settings import PROJECT_ROOT, get_settings
from src.anomalies.explainer import LEAD_DISCLAIMER
from src.dashboard.data_access import (
    export_anonymized_findings,
    get_2026_paid_vs_contracted,
    get_anomaly_explorer_rows,
    get_executive_kpis,
    get_hospital_drg_heatmap,
    get_peer_distribution_for_anomaly,
    get_quality_scorecard_and_mix,
    get_severity_ladder_data,
    get_top_drg_landscape,
)

SEVERITY_ORDER = {"Without CC/MCC": 1, "no CC/MCC": 1, "CC": 2, "MCC": 3}


def _render_executive_overview(db_path: Path) -> None:
    st.header("Executive Overview & Top-DRG Landscape")
    kpis = get_executive_kpis(db_path)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Hospitals Analyzed", f"{kpis['hospitals_analyzed']:,}")
    c2.metric(
        "DRG Rows Ingested",
        f"{kpis['drg_rows_ingested']:,}",
        delta=f"{kpis['quarantined_rows']:,} quarantined",
        delta_color="inverse",
    )
    c3.metric(
        "Anomalies Flagged",
        f"{kpis['anomalies_flagged']:,}",
        delta=f"{kpis['high_priority_anomalies']:,} High tier",
    )
    med_mc = f"{kpis['median_pct_of_medicare']:.1f}%" if kpis["median_pct_of_medicare"] is not None else "N/A"
    c4.metric("Median % of Medicare", med_mc)

    top_drg_df = get_top_drg_landscape(db_path)
    if top_drg_df.is_empty():
        st.info("No benchmarked or Medicare MS-DRG records found yet. Load CMS reference data and MRFs to populate this view.")
        return

    col_left, col_right = st.columns([1.2, 1.0])
    with col_left:
        st.subheader("Spend-Weighted Top MS-DRGs")
        chart_pd = top_drg_df.head(20).to_pandas()
        chart_pd["drg_label"] = chart_pd["ms_drg"] + " — " + chart_pd["drg_description"].str.slice(0, 32)
        fig_tree = px.treemap(
            chart_pd,
            path=["drg_label"],
            values="spend_weight",
            color="median_pct_of_medicare",
            color_continuous_scale="RdYlBu_r",
            hover_data=["anomaly_count", "median_commercial_rate", "medicare_discharges"],
            title="Top MS-DRGs Sized by Spend Weight & Colored by Median % of Medicare",
        )
        fig_tree.update_layout(margin=dict(t=40, l=10, r=10, b=10))
        st.plotly_chart(fig_tree, use_container_width=True)

    with col_right:
        st.subheader("Top MS-DRG Summary")
        st.dataframe(
            top_drg_df.select(
                [
                    "ms_drg",
                    "drg_description",
                    "median_commercial_rate",
                    "median_pct_of_medicare",
                    "anomaly_count",
                    "total_exposure_vs_peer",
                ]
            ).to_pandas(),
            use_container_width=True,
            hide_index=True,
        )

    st.subheader("Anonymized Hospital × Top-DRG % of Medicare Heatmap")
    heat_df = get_hospital_drg_heatmap(db_path)
    if heat_df.is_empty():
        st.info("No commercial `% of Medicare` benchmarks available yet for the hospital heatmap.")
    else:
        pivoted = heat_df.pivot(
            on="ms_drg",
            index="hospital_anon_id",
            values="median_pct_of_medicare",
        ).sort("hospital_anon_id")
        hosp_ids = pivoted["hospital_anon_id"].to_list()
        drg_cols = [c for c in pivoted.columns if c != "hospital_anon_id"]
        z_matrix = pivoted.select(drg_cols).to_numpy()

        fig_heat = go.Figure(
            data=go.Heatmap(
                z=z_matrix,
                x=[f"DRG {d}" for d in drg_cols],
                y=hosp_ids,
                colorscale="YlOrRd",
                colorbar=dict(title="% of Medicare"),
                hovertemplate="Hospital: %{y}<br>%{x}<br>% of Medicare: %{z:.1f}%<extra></extra>",
            )
        )
        fig_heat.update_layout(
            height=max(360, 28 * len(hosp_ids) + 120),
            margin=dict(t=20, l=10, r=10, b=20),
            xaxis_title="MS-DRG",
            yaxis_title="Anonymized Hospital ID",
        )
        st.plotly_chart(fig_heat, use_container_width=True)


def _render_anomaly_explorer(db_path: Path) -> None:
    st.header("Anomaly Explorer & Auditor Explainability Cards")
    all_rows = get_anomaly_explorer_rows(db_path)
    if all_rows.is_empty():
        st.info("No anomaly leads flagged yet in DuckDB.")
        return

    drg_opts = ["All"] + sorted(all_rows["ms_drg"].drop_nulls().unique().to_list())
    pg_opts = ["All"] + sorted(all_rows["peer_group_key"].drop_nulls().unique().to_list())
    type_opts = ["All"] + sorted(all_rows["anomaly_type"].drop_nulls().unique().to_list())
    method_opts = ["All"] + sorted(all_rows["conversion_method"].drop_nulls().unique().to_list())

    f1, f2, f3, f4, f5 = st.columns(5)
    sel_drg = f1.selectbox("MS-DRG", drg_opts)
    sel_pg = f2.selectbox("Peer Group", pg_opts)
    sel_type = f3.selectbox("Anomaly Type", type_opts)
    sel_method = f4.selectbox("Payment Method", method_opts)
    min_sev = f5.slider("Min Severity", 0, 100, 0, step=5)

    filtered = get_anomaly_explorer_rows(
        db_path,
        ms_drg=sel_drg,
        peer_group_key=sel_pg,
        anomaly_type=sel_type,
        conversion_method=sel_method,
        min_severity=float(min_sev),
    )

    st.caption(f"Showing {filtered.height} anonymized investigation lead(s).")
    if filtered.is_empty():
        return

    table_cols = [
        "anomaly_id",
        "hospital_anon_id",
        "state",
        "ms_drg",
        "payer_name",
        "anomaly_type",
        "severity_tier",
        "severity_score",
        "ml_anomaly_score",
        "confidence_boosted",
        "normalized_dollars_per_case",
        "wage_adjusted_peer_median",
        "pct_of_medicare",
        "conversion_method",
    ]
    st.dataframe(filtered.select(table_cols).to_pandas(), use_container_width=True, hide_index=True)

    options = [
        f"{r['anomaly_id']} | {r['hospital_anon_id']} | DRG {r['ms_drg']} | {r['payer_name']} | {r['anomaly_type']}"
        for r in filtered.to_dicts()
    ]
    chosen_label = st.selectbox("Select Flag for Auditor Card", options)
    chosen_idx = options.index(chosen_label)
    flag = filtered.to_dicts()[chosen_idx]

    st.subheader(f"Auditor Card — {flag['hospital_anon_id']} | MS-DRG {flag['ms_drg']} ({flag['payer_name']})")
    left, right = st.columns([1.15, 1.0])

    with left:
        st.markdown(f"**Explanation:** {flag['explanation_text']}")
        st.markdown(f"**Likely Root Cause:** `{flag['root_cause_hypothesis']}`")
        st.markdown(
            f"**Normalization Math (`{flag['conversion_method']}`):** "
            f"`{flag.get('conversion_formula') or 'Direct cash price'}`"
        )
        if flag.get("assumption_note"):
            st.caption(flag["assumption_note"])
        if flag.get("sensitivity_low_rate") is not None and flag.get("sensitivity_high_rate") is not None:
            st.caption(
                f"Sensitivity Bounds: ${flag['sensitivity_low_rate']:,.0f} – ${flag['sensitivity_high_rate']:,.0f}"
            )
        st.warning(flag.get("disclaimer") or LEAD_DISCLAIMER)

    with right:
        if flag.get("peer_group_key"):
            peer_df = get_peer_distribution_for_anomaly(
                db_path,
                peer_group_key=flag["peer_group_key"],
                ms_drg=flag["ms_drg"],
                rate_category=flag.get("rate_category") or "commercial",
            )
            if not peer_df.is_empty():
                peer_pd = peer_df.to_pandas()
                peer_pd["is_selected"] = peer_pd["hospital_anon_id"] == flag["hospital_anon_id"]
                fig_box = px.box(
                    peer_pd,
                    y="wage_adj_dollars",
                    points="all",
                    hover_data=["hospital_anon_id", "payer_name", "pct_of_medicare"],
                    title=f"Peer Distribution (Wage-Adj $/Case) — DRG {flag['ms_drg']}",
                )
                sel_points = peer_pd[peer_pd["is_selected"]]
                if not sel_points.empty:
                    fig_box.add_trace(
                        go.Scatter(
                            x=[0] * len(sel_points),
                            y=sel_points["wage_adj_dollars"],
                            mode="markers",
                            marker=dict(color="red", size=14, symbol="diamond"),
                            name=flag["hospital_anon_id"],
                        )
                    )
                if flag.get("medicare_expected_payment"):
                    fig_box.add_hline(
                        y=flag["medicare_expected_payment"],
                        line_dash="dash",
                        line_color="green",
                        annotation_text=f"Medicare Benchmark (${flag['medicare_expected_payment']:,.0f})",
                    )
                st.plotly_chart(fig_box, use_container_width=True)


def _render_severity_and_2026_paid(db_path: Path) -> None:
    st.header("Severity Inversions & 2026 Actual vs. Contracted")

    st.subheader("MS-DRG Severity Ladder (Clinical Coherence Check)")
    sev_df = get_severity_ladder_data(db_path)
    if sev_df.is_empty():
        st.info("No severity-family DRG data available.")
    else:
        families = sorted(sev_df["severity_family"].drop_nulls().unique().to_list())
        sel_fam = st.selectbox("Select Severity Family", families)
        fam_df = sev_df.filter(pl.col("severity_family") == sel_fam).to_pandas()
        fam_df["tier_rank"] = fam_df["severity_tier"].map(SEVERITY_ORDER).fillna(1)
        fam_df = fam_df.sort_values(["hospital_anon_id", "payer_name", "tier_rank"])
        fam_df["series_label"] = fam_df["hospital_anon_id"] + " | " + fam_df["payer_name"]

        inverted_series = set(fam_df.loc[fam_df["is_inverted"], "series_label"])
        fam_df["status"] = fam_df["series_label"].apply(
            lambda lbl: "Inverted" if lbl in inverted_series else "Coherent"
        )

        fig_sev = px.line(
            fam_df,
            x="severity_tier",
            y="normalized_dollars_per_case",
            color="status",
            line_group="series_label",
            markers=True,
            hover_data=["hospital_anon_id", "payer_name", "ms_drg", "conversion_method"],
            color_discrete_map={"Inverted": "#d62728", "Coherent": "#1f77b4"},
            category_orders={"severity_tier": ["Without CC/MCC", "no CC/MCC", "CC", "MCC"]},
            title=f"Severity Ladder for MS-DRG Family {sel_fam} (Red = Inverted Tier Pricing)",
        )
        st.plotly_chart(fig_sev, use_container_width=True)

    st.subheader("Contracted $/Case vs. 2026 Actual Allowed Amounts (Median & P10–P90)")
    paid_df = get_2026_paid_vs_contracted(db_path)
    if paid_df.is_empty():
        st.info("No 2026 actual allowed-amount rows (`median_allowed_amount`) loaded yet.")
    else:
        paid_pd = paid_df.to_pandas()
        paid_pd["err_plus"] = (paid_pd["allowed_p90"] - paid_pd["median_allowed_amount"]).clip(lower=0)
        paid_pd["err_minus"] = (paid_pd["median_allowed_amount"] - paid_pd["allowed_p10"]).clip(lower=0)
        fig_paid = px.scatter(
            paid_pd,
            x="normalized_dollars_per_case",
            y="median_allowed_amount",
            error_y="err_plus",
            error_y_minus="err_minus",
            color="ms_drg",
            size="claim_count" if paid_pd["claim_count"].notna().any() else None,
            hover_data=["hospital_anon_id", "payer_name", "claim_count", "paid_vs_contracted_diff_pct"],
            title="Contracted Rate vs. 2026 Actual Median Allowed (with P10–P90 Range)",
        )
        max_axis = max(
            float(paid_pd["normalized_dollars_per_case"].max() or 1),
            float(paid_pd["allowed_p90"].fillna(paid_pd["median_allowed_amount"]).max() or 1),
        )
        fig_paid.add_shape(
            type="line",
            x0=0,
            y0=0,
            x1=max_axis,
            y1=max_axis,
            line=dict(dash="dash", color="gray"),
        )
        st.plotly_chart(fig_paid, use_container_width=True)


def _render_quality_scorecard(db_path: Path) -> None:
    st.header("Data Engineering & Quality Scorecard")
    scorecard_df, ingestion_df, mix_df = get_quality_scorecard_and_mix(db_path)

    if scorecard_df.is_empty():
        st.info("No ingested MRF rows found yet.")
        return

    if not ingestion_df.is_empty():
        merged = scorecard_df.join(
            ingestion_df.group_by("hospital_anon_id").agg(
                pl.col("schema_version").unique().sort().str.join(", ").alias("schema_formats"),
                pl.col("distinct_codes_raw").max().alias("distinct_codes_raw"),
                pl.col("distinct_payers_raw").max().alias("distinct_payers_raw"),
            ),
            on="hospital_anon_id",
            how="left",
        )
    else:
        merged = scorecard_df

    st.subheader("Per-Hospital Anonymized Quality Scorecard")
    st.dataframe(merged.to_pandas(), use_container_width=True, hide_index=True)

    c1, c2 = st.columns(2)
    with c1:
        q_pd = scorecard_df.select(
            [
                "hospital_anon_id",
                "pct_ghost_rates",
                "pct_apr_drg_mixups",
                "pct_missing_fields",
                "pct_paid_integrity_errors",
            ]
        ).to_pandas().melt(
            id_vars="hospital_anon_id",
            var_name="quarantine_category",
            value_name="pct_of_rows",
        )
        fig_q = px.bar(
            q_pd,
            x="hospital_anon_id",
            y="pct_of_rows",
            color="quarantine_category",
            barmode="stack",
            title="Quarantine Rate Breakdown (%) per Anonymized Hospital",
        )
        st.plotly_chart(fig_q, use_container_width=True)

    with c2:
        if not mix_df.is_empty():
            fig_mix = px.bar(
                mix_df.to_pandas(),
                x="hospital_anon_id",
                y="rate_count",
                color="conversion_method",
                barmode="stack",
                title="Payment Method Mix per Anonymized Hospital",
            )
            st.plotly_chart(fig_mix, use_container_width=True)
        else:
            st.info("No normalized payment methods recorded yet.")


def main() -> None:
    st.set_page_config(
        page_title="MediRate AI — MS-DRG Payment Anomaly Audit",
        page_icon="🏥",
        layout="wide",
    )
    st.markdown(
        """
        <style>
        div[data-testid="stMetric"] {
            background: rgba(15, 23, 42, 0.55);
            border: 1px solid rgba(56, 189, 248, 0.22);
            border-radius: 12px;
            padding: 12px 16px;
        }
        div[data-testid="stAlert"] {
            border-radius: 10px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    settings = get_settings()
    db_path = settings.duckdb_path

    st.sidebar.title("MediRate AI (MS-DRG Audit)")
    st.sidebar.caption("Privacy-safe public views (`v_public_*` only)")
    page = st.sidebar.radio(
        "Navigation",
        (
            "1. Executive Overview & Top-DRGs",
            "2. Anomaly Explorer & Auditor Cards",
            "3. Severity Inversions & 2026 Paid",
            "4. Data Engineering & Scorecard",
        ),
    )

    st.sidebar.divider()
    if st.sidebar.button("Export Anonymized Top-DRG Findings", type="primary"):
        md_path, csv_path = export_anonymized_findings(
            db_path=db_path,
            reports_dir=PROJECT_ROOT / "reports",
        )
        st.sidebar.success(f"Exported:\n- `{md_path.name}`\n- `{csv_path.name}`")
        st.sidebar.download_button(
            "Download investigation_leads.md",
            data=md_path.read_text(encoding="utf-8"),
            file_name="investigation_leads.md",
            mime="text/markdown",
        )
        st.sidebar.download_button(
            "Download top_anomalies.csv",
            data=csv_path.read_text(encoding="utf-8"),
            file_name="top_anomalies.csv",
            mime="text/csv",
        )

    st.sidebar.info(LEAD_DISCLAIMER)

    if page.startswith("1."):
        _render_executive_overview(db_path)
    elif page.startswith("2."):
        _render_anomaly_explorer(db_path)
    elif page.startswith("3."):
        _render_severity_and_2026_paid(db_path)
    else:
        _render_quality_scorecard(db_path)


if __name__ == "__main__":
    main()

"""Tests for Streamlit dashboard public-view queries, privacy, and anonymized report exports."""

from __future__ import annotations

import json
import re
from pathlib import Path

from src.acquisition.load_cms_reference import (
    load_hcris_and_impact,
    load_hospital_general_info,
    load_ipps_table5,
)
from src.anomalies.detector import detect_anomalies
from src.anomalies.explainer import LEAD_DISCLAIMER
from src.benchmarks.compute_benchmarks import populate_benchmarks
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
from src.db.schema import get_connection
from src.normalization.normalize_rates import normalize_clean_rates
from src.quality.validator import audit_raw_mrf_drg


def test_dashboard_only_queries_public_views() -> None:
    """Ensure src/dashboard/data_access.py and app.py never query raw non-public tables."""
    da_source = Path("src/dashboard/data_access.py").read_text(encoding="utf-8")
    app_source = Path("src/dashboard/app.py").read_text(encoding="utf-8")

    forbidden_tables = (
        "dim_hospitals",
        "dim_medicare_provider_drg",
        "raw_mrf_drg",
        "clean_mrf_drg",
        "mrf_quarantine",
        "fact_drg_rates_normalized",
        "fact_drg_benchmarks",
        "fact_anomalies",
    )
    for tbl in forbidden_tables:
        assert not re.search(rf"\b{tbl}\b", da_source), f"data_access.py must not query {tbl}"
        assert not re.search(rf"\b{tbl}\b", app_source), f"app.py must not query {tbl}"


def test_dashboard_queries_and_export_anonymized(tmp_path: Path) -> None:
    """Verify all 4 dashboard datasets and anonymized report exports contain zero real names/CCNs."""
    db_file = tmp_path / "dash_test.duckdb"
    secret_names = [
        "Classified Medical Center Alpha",
        "Classified Medical Center Beta",
        "Classified Medical Center Gamma",
        "Classified Medical Center Delta",
    ]
    secret_ccns = ["050101", "050102", "050103", "050104"]

    hosp_csv = tmp_path / "hosp.csv"
    hosp_csv.write_text(
        "\n".join(
            ["Facility ID,Facility Name,State,City/Town,Hospital Type,Hospital Ownership"]
            + [
                f"{ccn},{name},CA,Los Angeles,Acute Care Hospitals,Voluntary non-profit - Private"
                for ccn, name in zip(secret_ccns, secret_names)
            ]
        ),
        encoding="utf-8",
    )
    load_hospital_general_info(hosp_csv, db_path=db_file)

    hcris_csv = tmp_path / "hcris.csv"
    hcris_csv.write_text(
        "\n".join(
            ["Provider CCN,CBSA,Wage Index,CCR,Teaching Status,Urban Rural,Beds"]
            + [f"{ccn},31080,1.0,0.25,Major Teaching,urban,500" for ccn in secret_ccns]
        ),
        encoding="utf-8",
    )
    load_hcris_and_impact(hcris_csv, db_path=db_file)

    ipps_csv = tmp_path / "ipps.csv"
    ipps_csv.write_text(
        "\n".join(
            [
                "MS-DRG,MDC,TYPE,MS-DRG Title,Weights,Geometric mean LOS,Arithmetic mean LOS",
                "871,18,MED,SEPTICEMIA W MCC,1.9309,5.1,6.5",
                "872,18,MED,SEPTICEMIA W/O MCC,1.0281,3.5,4.3",
            ]
        ),
        encoding="utf-8",
    )
    load_ipps_table5(ipps_csv, db_path=db_file)

    conn = get_connection(db_file)
    try:
        rows = [
            ("D1", "H_050101", "050101", secret_names[0], "871", 35000.0, 100000.0, 25000.0, 34000.0, 28000.0, 40000.0, 20),
            ("D2", "H_050102", "050102", secret_names[1], "871", 36000.0, 100000.0, 26000.0, 35500.0, 29000.0, 42000.0, 18),
            ("D3", "H_050103", "050103", secret_names[2], "871", 35500.0, 100000.0, 25500.0, 35000.0, 28500.0, 41500.0, 16),
            ("D4", "H_050104", "050104", secret_names[3], "871", 96000.0, 480000.0, 27000.0, 42000.0, 25000.0, 90000.0, 24),
            ("D5", "H_050101", "050101", secret_names[0], "872", 45000.0, 90000.0, 20000.0, None, None, None, None),
        ]
        for rid, hid, ccn, hname, drg, rate, gross, cash, med_a, p10, p90, cnt in rows:
            conn.execute(
                """
                INSERT INTO raw_mrf_drg (
                    raw_id, hospital_id, source_file_name, schema_version,
                    hospital_name_raw, provider_ccn_raw, code_type_raw, code_raw,
                    description_raw, payer_name_raw, plan_name_raw, setting_raw,
                    methodology_raw, standard_charge_dollar_raw, gross_charge_raw,
                    discounted_cash_price_raw, median_allowed_amount_raw,
                    allowed_p10_raw, allowed_p90_raw, claim_count_raw, extra_attributes
                ) VALUES (?, ?, 'dash.json', 'cms_v3_2026_json', ?, ?, 'MS-DRG', ?,
                          'Sepsis', 'Aetna', 'PPO', 'inpatient', 'case rate',
                          ?, ?, ?, ?, ?, ?, ?, '{"rate_type":"negotiated_dollar"}')
                """,
                [rid, hid, hname, ccn, drg, rate, gross, cash, med_a, p10, p90, cnt],
            )
    finally:
        conn.close()

    audit_raw_mrf_drg(db_path=db_file)
    normalize_clean_rates(db_path=db_file)
    populate_benchmarks(db_path=db_file, min_peer_group_size=3)
    detect_anomalies(db_path=db_file, contamination=0.20)

    kpis = get_executive_kpis(db_file)
    assert kpis["hospitals_analyzed"] == 4
    assert kpis["drg_rows_ingested"] == 5
    assert kpis["anomalies_flagged"] >= 2

    top_drgs = get_top_drg_landscape(db_file)
    assert not top_drgs.is_empty()

    heat = get_hospital_drg_heatmap(db_file)
    assert not heat.is_empty()

    explorer = get_anomaly_explorer_rows(db_file, ms_drg="871")
    assert not explorer.is_empty()
    first_anom = explorer.to_dicts()[0]
    peer_dist = get_peer_distribution_for_anomaly(
        db_file,
        peer_group_key=first_anom["peer_group_key"],
        ms_drg=first_anom["ms_drg"],
        rate_category=first_anom["rate_category"],
    )
    assert peer_dist.height == 4

    sev = get_severity_ladder_data(db_file)
    assert not sev.is_empty()
    assert sev.filter(sev["is_inverted"]).height >= 1

    paid = get_2026_paid_vs_contracted(db_file)
    assert paid.height == 4

    scorecard, ingestion_stats, payment_mix = get_quality_scorecard_and_mix(db_file)
    assert scorecard.height == 4
    assert ingestion_stats.height == 4
    assert payment_mix.height == 4

    reports_dir = tmp_path / "reports"
    md_path, csv_path = export_anonymized_findings(db_file, reports_dir=reports_dir)
    assert md_path.exists()
    assert csv_path.exists()

    md_text = md_path.read_text(encoding="utf-8")
    csv_text = csv_path.read_text(encoding="utf-8")
    assert LEAD_DISCLAIMER in md_text
    assert "HOSP_001" in md_text or "HOSP_004" in md_text
    for secret in secret_names + secret_ccns:
        assert secret not in md_text
        assert secret not in csv_text


def test_streamlit_app_renders_cleanly_via_apptest() -> None:
    """Smoke-test src/dashboard/app.py using Streamlit AppTest against initialized DB."""
    from streamlit.testing.v1 import AppTest

    app_path = Path(__file__).resolve().parent.parent / "src" / "dashboard" / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=15)
    at.run()
    assert not at.exception

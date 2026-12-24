"""Tests for all 5 anomaly detectors, false-positive controls, ML confirmation, and explainability."""

from __future__ import annotations

import json
from pathlib import Path

from src.acquisition.load_cms_reference import (
    load_hcris_and_impact,
    load_hospital_general_info,
    load_ipps_table5,
)
from src.anomalies.detector import detect_anomalies
from src.anomalies.explainer import LEAD_DISCLAIMER
from src.benchmarks.compute_benchmarks import populate_benchmarks
from src.db.schema import get_connection
from src.normalization.normalize_rates import normalize_clean_rates
from src.quality.validator import audit_raw_mrf_drg


def _add_raw(
    conn,
    raw_id: str,
    hid: str,
    ccn: str,
    hname: str,
    ms_drg: str,
    payer: str,
    rate: float,
    gross: float,
    cash: float | None = None,
    *,
    med_allowed: float | None = None,
    p10: float | None = None,
    p90: float | None = None,
    claims: int | None = None,
    methodology: str = "case rate",
    rate_type: str = "negotiated_dollar",
) -> None:
    conn.execute(
        """
        INSERT INTO raw_mrf_drg (
            raw_id, hospital_id, source_file_name, schema_version,
            hospital_name_raw, provider_ccn_raw, code_type_raw, code_raw,
            description_raw, payer_name_raw, plan_name_raw, setting_raw,
            methodology_raw, standard_charge_dollar_raw, gross_charge_raw,
            discounted_cash_price_raw, median_allowed_amount_raw,
            allowed_p10_raw, allowed_p90_raw, claim_count_raw, extra_attributes
        ) VALUES (?, ?, 'anom.json', 'cms_v3_2026_json', ?, ?, 'MS-DRG', ?,
                  'DRG Desc', ?, 'PPO', 'inpatient', ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            raw_id,
            hid,
            hname,
            ccn,
            ms_drg,
            payer,
            methodology,
            rate,
            gross,
            cash,
            med_allowed,
            p10,
            p90,
            claims,
            json.dumps({"rate_type": rate_type}),
        ],
    )


def test_five_detectors_false_positive_controls_and_explainer(tmp_path: Path) -> None:
    """Exercise all 5 anomaly detectors, false-positive guardrails, and explainer output."""
    db_file = tmp_path / "anomalies_test.duckdb"

    hosp_csv = tmp_path / "hosp.csv"
    hosp_csv.write_text(
        "\n".join(
            [
                "Facility ID,Facility Name,State,City/Town,Hospital Type,Hospital Ownership",
                "050001,Secret Hospital One,CA,Los Angeles,Acute Care Hospitals,Voluntary non-profit - Private",
                "050002,Secret Hospital Two,CA,San Diego,Acute Care Hospitals,Voluntary non-profit - Private",
                "050003,Secret Hospital Three,CA,San Francisco,Acute Care Hospitals,Voluntary non-profit - Private",
                "050004,Secret Hospital Four,CA,Sacramento,Acute Care Hospitals,Voluntary non-profit - Private",
                "050005,Secret Hospital Five,CA,Fresno,Acute Care Hospitals,Voluntary non-profit - Private",
            ]
        ),
        encoding="utf-8",
    )
    load_hospital_general_info(hosp_csv, db_path=db_file)

    hcris_csv = tmp_path / "hcris.csv"
    hcris_csv.write_text(
        "\n".join(
            [
                "Provider CCN,CBSA,Wage Index,CCR,Teaching Status,Urban Rural,Beds",
                "050001,31080,1.0,0.25,Major Teaching,urban,500",
                "050002,41740,1.0,0.25,Major Teaching,urban,480",
                "050003,41860,1.0,0.25,Major Teaching,urban,460",
                "050004,40900,1.0,0.20,Major Teaching,urban,420",
                "050005,23420,1.0,0.25,Major Teaching,urban,410",
            ]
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
                "470,08,SURG,MAJOR HIP AND KNEE JOINT REPLACEMENT W/O MCC,1.8942,1.6,2.0",
            ]
        ),
        encoding="utf-8",
    )
    load_ipps_table5(ipps_csv, db_path=db_file)

    conn = get_connection(db_file)
    try:
        # Baseline tight peer cluster for DRG 871 across H1..H3 (~35k-36k, gross=100k, cash=25k)
        _add_raw(conn, "R_H1_871", "H_050001", "050001", "Secret Hospital One", "871", "Aetna", 35000.0, 100000.0, 25000.0, med_allowed=34500.0, p10=28000.0, p90=41000.0, claims=25)
        _add_raw(conn, "R_H2_871", "H_050002", "050002", "Secret Hospital Two", "871", "Aetna", 36000.0, 100000.0, 26000.0, med_allowed=35500.0, p10=29000.0, p90=42000.0, claims=20)
        _add_raw(conn, "R_H3_871", "H_050003", "050003", "Secret Hospital Three", "871", "Aetna", 35500.0, 100000.0, 25500.0, med_allowed=35000.0, p10=29000.0, p90=41500.0, claims=18)

        # H4 on DRG 871:
        # - Extreme high peer outlier ($98,000 vs ~35,500)
        # - Gross charge $500,000 (>4x peer gross $100,000) with CCR=0.20 -> CHARGE_COST_DISCONNECT
        # - Cash price $45,000 > commercial median if only low comm or wait: here comm=98k, so let's make H5 test CASH_EXCEEDS_COMMERCIAL_MEDIAN
        _add_raw(conn, "R_H4_871", "H_050004", "050004", "Secret Hospital Four", "871", "Aetna", 98000.0, 500000.0, 26000.0, med_allowed=95000.0, p10=80000.0, p90=110000.0, claims=30)

        # H5 on DRG 871:
        # - Extreme low peer outlier ($8,000 vs ~35,500) -> PEER_RATE_OUTLIER_LOW
        # - Cash price $24,000 > hospital's commercial median $8,000 -> CASH_EXCEEDS_COMMERCIAL_MEDIAN
        # - 2026 claim_count=5 (<11): divergence should NOT trigger Detector 4 (false-positive control!)
        _add_raw(conn, "R_H5_871", "H_050005", "050005", "Secret Hospital Five", "871", "Aetna", 8000.0, 100000.0, 24000.0, med_allowed=22000.0, p10=5000.0, p90=35000.0, claims=5)

        # H1 on DRG 872 (w/o MCC): priced at $45,000 > H1's 871 ($35,000) -> DRG_SEVERITY_INVERSION on H1 871!
        _add_raw(conn, "R_H1_872", "H_050001", "050001", "Secret Hospital One", "872", "Aetna", 45000.0, 90000.0, 20000.0)

        # H2 on DRG 470: negotiated rate $60,000 > gross_charge $50,000 -> NEGOTIATED_EXCEEDS_GROSS
        # Plus 2026 claims=15 (>=11), median_allowed=25,000 (>40% divergence) -> PAID_CONTRACTED_DIVERGENCE
        _add_raw(conn, "R_H2_470", "H_050002", "050002", "Secret Hospital Two", "470", "Aetna", 60000.0, 50000.0, 22000.0, med_allowed=25000.0, p10=18000.0, p90=32000.0, claims=15)

        # H3 on DRG 470: claims=14 (>=11), median_allowed close to contracted, but p90/p10 = 60000/15000 = 4.0 > 3.0 -> STOP_LOSS_DISPERSION
        _add_raw(conn, "R_H3_470", "H_050003", "050003", "Secret Hospital Three", "470", "Aetna", 32000.0, 80000.0, 20000.0, med_allowed=31000.0, p10=15000.0, p90=60000.0, claims=14)
        _add_raw(conn, "R_H1_470", "H_050001", "050001", "Secret Hospital One", "470", "Aetna", 31000.0, 80000.0, 20000.0, med_allowed=30500.0, p10=24000.0, p90=38000.0, claims=16)
    finally:
        conn.close()

    audit_raw_mrf_drg(db_path=db_file)
    normalize_clean_rates(db_path=db_file)
    populate_benchmarks(db_path=db_file, min_peer_group_size=3)
    summary = detect_anomalies(db_path=db_file, contamination=0.20)

    assert summary.total_anomalies_flagged > 0
    assert "PEER_RATE_OUTLIER_HIGH" in summary.by_anomaly_type
    assert "PEER_RATE_OUTLIER_LOW" in summary.by_anomaly_type
    assert "DRG_SEVERITY_INVERSION" in summary.by_anomaly_type
    assert "NEGOTIATED_EXCEEDS_GROSS" in summary.by_anomaly_type
    assert "CASH_EXCEEDS_COMMERCIAL_MEDIAN" in summary.by_anomaly_type
    assert "CHARGE_COST_DISCONNECT" in summary.by_anomaly_type
    assert "PAID_CONTRACTED_DIVERGENCE" in summary.by_anomaly_type
    assert "STOP_LOSS_DISPERSION" in summary.by_anomaly_type
    assert summary.confidence_boosted_count >= 1

    conn = get_connection(db_file, read_only=True)
    try:
        # False-positive control: H5_871 had claim_count=5 (<11) so must NOT have PAID_CONTRACTED_DIVERGENCE
        h5_paid = conn.execute(
            """
            SELECT COUNT(*) FROM fact_anomalies
            WHERE rate_id = 'RATE_R_H5_871' AND anomaly_type = 'PAID_CONTRACTED_DIVERGENCE'
            """
        ).fetchone()[0]
        assert h5_paid == 0

        # Public view privacy & narrative quality check
        pub_rows = conn.execute(
            """
            SELECT hospital_anon_id, anomaly_type, explanation_text,
                   root_cause_hypothesis, disclaimer, is_lead_disclaimer
            FROM v_public_anomalies
            """
        ).fetchall()
        assert len(pub_rows) == summary.total_anomalies_flagged
        for anon_id, atype, expl, root_cause, disclaimer, is_lead in pub_rows:
            assert anon_id.startswith("HOSP_")
            assert "Secret Hospital" not in expl
            assert "05000" not in expl
            assert len(expl.split(". ")) >= 2
            assert root_cause.strip() != ""
            assert disclaimer == LEAD_DISCLAIMER
            assert is_lead is True
    finally:
        conn.close()

"""Tests for $/case DRG normalization, fallback rules, sensitivity bounds, and unconvertible quarantine."""

from __future__ import annotations

import json
from pathlib import Path

from src.acquisition.load_cms_reference import (
    load_hcris_and_impact,
    load_hospital_general_info,
    load_ipps_table5,
    load_medicare_provider_drg,
)
from src.db.schema import get_connection
from src.normalization.normalize_rates import normalize_clean_rates
from src.quality.validator import audit_raw_mrf_drg


def _insert_raw(conn, raw_id: str, **overrides) -> None:
    defaults = {
        "raw_id": raw_id,
        "hospital_id": "H_050025",
        "source_file_name": "norm_test.json",
        "schema_version": "cms_v3_2026_json",
        "hospital_name_raw": "UC San Diego Health",
        "provider_ccn_raw": "050025",
        "code_type_raw": "MS-DRG",
        "code_raw": "871",
        "description_raw": "Septicemia w MCC",
        "payer_name_raw": "Aetna",
        "plan_name_raw": "PPO",
        "billing_class_raw": "facility",
        "setting_raw": "inpatient",
        "methodology_raw": "case rate",
        "standard_charge_dollar_raw": 40000.0,
        "standard_charge_percentage_raw": None,
        "gross_charge_raw": None,
        "discounted_cash_price_raw": None,
        "estimated_amount_raw": None,
        "median_allowed_amount_raw": 38000.0,
        "allowed_p10_raw": 31000.0,
        "allowed_p90_raw": 45000.0,
        "claim_count_raw": 20,
        "effective_date_raw": "2026-01-15",
        "extra_attributes": json.dumps({"rate_type": "negotiated_dollar"}),
    }
    defaults.update(overrides)
    cols = list(defaults.keys())
    conn.execute(
        f"INSERT INTO raw_mrf_drg ({', '.join(cols)}) VALUES ({', '.join(['?'] * len(cols))})",
        [defaults[c] for c in cols],
    )


def test_normalize_all_methods_and_quarantines(tmp_path: Path) -> None:
    """Verify Case Rate, Per Diem, Pct of Charges (+CMS fallback), Estimated Allowed, and Quarantines."""
    db_file = tmp_path / "norm_test.duckdb"

    hosp_csv = tmp_path / "hosp.csv"
    hosp_csv.write_text(
        "\n".join(
            [
                "Facility ID,Facility Name,State,City/Town,Hospital Type,Hospital Ownership",
                "050025,UC San Diego Health,CA,San Diego,Acute Care Hospitals,Voluntary non-profit - Other",
            ]
        ),
        encoding="utf-8",
    )
    load_hospital_general_info(hosp_csv, db_path=db_file)

    hcris_csv = tmp_path / "hcris.csv"
    hcris_csv.write_text(
        "\n".join(
            [
                "Provider CCN,Wage Index,CCR",
                "050025,1.38,0.25",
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
                "470,08,SURG,MAJOR HIP AND KNEE JOINT REPLACEMENT W/O MCC,1.8942,1.6,2.0",
                "291,05,MED,HEART FAILURE AND SHOCK W MCC,1.2695,4.1,5.2",
                "064,01,MED,INTRACRANIAL HEMORRHAGE W MCC,1.9302,4.4,5.8",
            ]
        ),
        encoding="utf-8",
    )
    load_ipps_table5(ipps_csv, db_path=db_file)

    medicare_csv = tmp_path / "medicare.csv"
    medicare_csv.write_text(
        "\n".join(
            [
                "Rndrng_Prvdr_CCN,Rndrng_Prvdr_State_Abrvtn,DRG_Cd,Tot_Dschrgs,Avg_Submtd_Cvrd_Chrg,Avg_Tot_Pymt_Amt,Avg_Mdcr_Pymt_Amt",
                "050025,CA,470,180,100000.0,22000.0,19000.0",
            ]
        ),
        encoding="utf-8",
    )
    load_medicare_provider_drg(medicare_csv, db_path=db_file, target_drgs={"470"})

    conn = get_connection(db_file)
    try:
        # MRF gross & cash rows for DRG 871 (shared across negotiated rows for 871)
        _insert_raw(
            conn,
            "RAW_GROSS_871",
            code_raw="871",
            payer_name_raw="",
            plan_name_raw="",
            methodology_raw="gross",
            standard_charge_dollar_raw=120000.0,
            median_allowed_amount_raw=None,
            allowed_p10_raw=None,
            allowed_p90_raw=None,
            claim_count_raw=None,
            extra_attributes=json.dumps({"rate_type": "gross"}),
        )
        _insert_raw(
            conn,
            "RAW_CASH_871",
            code_raw="871",
            payer_name_raw="",
            plan_name_raw="",
            methodology_raw="discounted_cash",
            standard_charge_dollar_raw=48000.0,
            median_allowed_amount_raw=None,
            allowed_p10_raw=None,
            allowed_p90_raw=None,
            claim_count_raw=None,
            extra_attributes=json.dumps({"rate_type": "cash"}),
        )

        # 1. Case rate on DRG 871
        _insert_raw(conn, "RAW_CASE_871", code_raw="871", standard_charge_dollar_raw=42000.0)

        # 2. Per diem on DRG 871 (gmlos=5.1, amlos=6.5) -> 8000 * 5.1 = 40800; low=8000*2=16000; high=8000*6.5=52000
        _insert_raw(
            conn,
            "RAW_PD_871",
            code_raw="871",
            payer_name_raw="BlueCross",
            methodology_raw="per diem",
            standard_charge_dollar_raw=8000.0,
            extra_attributes=json.dumps({"rate_type": "per_diem"}),
        )

        # 3. Percent of charges on DRG 871 using hospital's own MRF gross row (120000 * 0.50 = 60000)
        _insert_raw(
            conn,
            "RAW_PCT_871",
            code_raw="871",
            payer_name_raw="Cigna",
            methodology_raw="percent of charges",
            standard_charge_dollar_raw=None,
            standard_charge_percentage_raw=50.0,
            extra_attributes=json.dumps({"rate_type": "negotiated_pct"}),
        )

        # 4. Percent of charges on DRG 470 using CMS avg_covered_charges fallback (100000 * 0.40 = 40000)
        _insert_raw(
            conn,
            "RAW_PCT_470_CMS",
            code_raw="470",
            payer_name_raw="United",
            methodology_raw="percent of charges",
            standard_charge_dollar_raw=None,
            standard_charge_percentage_raw=40.0,
            extra_attributes=json.dumps({"rate_type": "negotiated_pct"}),
        )

        # 5. Percent of charges on DRG 291 with NO MRF gross and NO CMS fallback -> UNCONVERTIBLE_PCT_NO_GROSS
        _insert_raw(
            conn,
            "RAW_PCT_291_NOGROSS",
            code_raw="291",
            payer_name_raw="Humana",
            methodology_raw="percent of charges",
            standard_charge_dollar_raw=None,
            standard_charge_percentage_raw=55.0,
            extra_attributes=json.dumps({"rate_type": "negotiated_pct"}),
        )

        # 6. Algorithm WITH estimated_amount -> ESTIMATED_ALLOWED
        _insert_raw(
            conn,
            "RAW_ALGO_OK",
            code_raw="064",
            payer_name_raw="Kaiser",
            methodology_raw="algorithm",
            standard_charge_dollar_raw=None,
            standard_charge_percentage_raw=50.0,
            estimated_amount_raw=51500.0,
            extra_attributes=json.dumps({"rate_type": "algorithm"}),
        )

        # 7. Algorithm WITHOUT estimated_amount -> UNCONVERTIBLE_METHOD
        _insert_raw(
            conn,
            "RAW_ALGO_BAD",
            code_raw="064",
            payer_name_raw="Molina",
            methodology_raw="algorithm",
            standard_charge_dollar_raw=None,
            standard_charge_percentage_raw=50.0,
            estimated_amount_raw=None,
            extra_attributes=json.dumps({"rate_type": "algorithm"}),
        )
    finally:
        conn.close()

    q_summary = audit_raw_mrf_drg(db_path=db_file)
    assert q_summary.clean_rows == 9
    assert q_summary.quarantined_rows == 0

    n_summary = normalize_clean_rates(db_path=db_file)
    assert n_summary.negotiated_rows_evaluated == 7
    assert n_summary.normalized_rows_written == 5
    assert n_summary.quarantined_unconvertible == 2
    assert n_summary.quarantined_by_reason == {
        "UNCONVERTIBLE_PCT_NO_GROSS": 1,
        "UNCONVERTIBLE_METHOD": 1,
    }

    conn = get_connection(db_file, read_only=True)
    try:
        rows = {
            r[0]: r[1:]
            for r in conn.execute(
                """
                SELECT rate_id, normalized_dollars_per_case, conversion_method, conversion_multiplier,
                       assumption_flag, sensitivity_low_rate, sensitivity_high_rate,
                       gross_charge, discounted_cash_price, estimated_cost,
                       median_allowed_amount, allowed_p10, allowed_p90, claim_count
                FROM fact_drg_rates_normalized
                """
            ).fetchall()
        }

        # Case rate + MRF gross/cash + estimated_cost = 120000 * 0.25 = 30000
        case_r = rows["RATE_RAW_CASE_871"]
        assert case_r[0] == 42000.0
        assert case_r[1] == "CASE_RATE"
        assert case_r[2] == 1.0
        assert case_r[6] == 120000.0
        assert case_r[7] == 48000.0
        assert case_r[8] == 30000.0
        assert case_r[9] == 38000.0
        assert case_r[12] == 20

        # Per diem: 8000 * 5.1 = 40800; low = 8000 * 2 = 16000; high = 8000 * 6.5 = 52000
        pd_r = rows["RATE_RAW_PD_871"]
        assert pd_r[0] == 40800.0
        assert pd_r[1] == "PER_DIEM_X_GMLOS"
        assert pd_r[2] == 5.1
        assert pd_r[4] == 16000.0
        assert pd_r[5] == 52000.0

        # Pct with MRF gross: 50% * 120000 = 60000
        pct_mrf = rows["RATE_RAW_PCT_871"]
        assert pct_mrf[0] == 60000.0
        assert pct_mrf[1] == "PCT_OF_CHARGES"
        assert pct_mrf[2] == 0.5
        assert pct_mrf[3] == "MRF_GROSS_CHARGE"

        # Pct with CMS fallback: 40% * 100000 = 40000, estimated_cost = 100000 * 0.25 = 25000
        pct_cms = rows["RATE_RAW_PCT_470_CMS"]
        assert pct_cms[0] == 40000.0
        assert pct_cms[1] == "PCT_OF_CHARGES"
        assert pct_cms[3] == "FALLBACK_CMS_GROSS"
        assert pct_cms[8] == 25000.0

        # Algorithm with estimated_allowed_amount
        algo_ok = rows["RATE_RAW_ALGO_OK"]
        assert algo_ok[0] == 51500.0
        assert algo_ok[1] == "ESTIMATED_ALLOWED"
        assert algo_ok[3] == "ESTIMATED_ALLOWED"

        # Verify privacy-safe public view exposes normalized rows without real names/CCNs
        pub = conn.execute(
            "SELECT hospital_anon_id, normalized_dollars_per_case, estimated_cost, cash_price FROM v_public_drg_rates"
        ).fetchall()
        assert len(pub) == 5
        assert all(r[0] == "HOSP_001" for r in pub)
    finally:
        conn.close()


def test_normalization_assumptions_doc_exists() -> None:
    """Verify docs/NORMALIZATION_ASSUMPTIONS.md documents formulas and fallbacks."""
    doc_path = Path("docs/NORMALIZATION_ASSUMPTIONS.md")
    assert doc_path.exists()
    text = doc_path.read_text(encoding="utf-8")
    for token in ("PER_DIEM_X_GMLOS", "FALLBACK_CMS_GROSS", "UNCONVERTIBLE_PCT_NO_GROSS", "UNCONVERTIBLE_METHOD", "estimated_cost"):
        assert token in text

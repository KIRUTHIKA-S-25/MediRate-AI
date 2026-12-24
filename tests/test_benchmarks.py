"""Tests for Medicare IPPS benchmarks, wage-adjusted peer grouping, and robust MAD/IQR stats."""

from __future__ import annotations

import json
from pathlib import Path

from src.acquisition.load_cms_reference import (
    load_hcris_and_impact,
    load_hospital_general_info,
    load_ipps_table5,
    load_medicare_provider_drg,
)
from src.benchmarks.compute_benchmarks import (
    assign_peer_groups,
    compute_medicare_expected_payment,
    compute_robust_z,
    compute_wage_adjusted_dollars,
    populate_benchmarks,
)
from src.db.schema import get_connection
from src.normalization.normalize_rates import normalize_clean_rates
from src.quality.validator import audit_raw_mrf_drg


def test_medicare_expected_payment_and_wage_adjustment() -> None:
    """Verify CMS_ACTUAL vs IPPS_MODELED selection and 0.676 labor-share wage adjustment."""
    actual_val, actual_src = compute_medicare_expected_payment(
        relative_weight=1.9309,
        wage_index=1.4,
        base_rate=6624.0,
        cms_actual_payment=22500.0,
        cms_discharges=15,
    )
    assert (actual_val, actual_src) == (22500.0, "CMS_ACTUAL")

    # discharges < 11 falls back to IPPS_MODELED with IME & DSH
    modeled_val, modeled_src = compute_medicare_expected_payment(
        relative_weight=2.0,
        wage_index=1.2,
        ime_factor=0.10,
        dsh_factor=0.05,
        base_rate=6000.0,
        labor_share=0.676,
        cms_actual_payment=22500.0,
        cms_discharges=8,
    )
    expected = round(2.0 * 6000.0 * (0.676 * 1.2 + 0.324) * 1.15, 2)
    assert modeled_src == "IPPS_MODELED"
    assert modeled_val == expected

    wage_adj = compute_wage_adjusted_dollars(28380.0, wage_index=1.2, labor_share=0.676)
    assert wage_adj == round(28380.0 / (0.676 * 1.2 + 0.324), 2)


def test_peer_group_hierarchical_fallback_and_zero_mad_z() -> None:
    """Ensure peer groups fall back cleanly to preserve >= 3 hospitals and handle MAD == 0."""
    hospitals = [
        {"hospital_id": "H1", "state": "CA", "hospital_type": "Acute Care Hospitals", "teaching_status": "Major Teaching", "urban_rural": "urban", "bed_count": 500, "cbsa": "31080"},
        {"hospital_id": "H2", "state": "CA", "hospital_type": "Acute Care Hospitals", "teaching_status": "Major Teaching", "urban_rural": "urban", "bed_count": 450, "cbsa": "31080"},
        {"hospital_id": "H3", "state": "CA", "hospital_type": "Acute Care Hospitals", "teaching_status": "Major Teaching", "urban_rural": "urban", "bed_count": 150, "cbsa": "41740"},
    ]
    groups = assign_peer_groups(hospitals, min_group_size=3)
    # H1+H2 share large_300plus (size 2 < 3), H3 is medium_100_299 -> all 3 fall back to CA|Major Teaching
    assert all(key == "CA|Major Teaching" and size == 3 for key, size in groups.values())

    # Zero MAD fallback uses IQR/1.349 or 5% floor, and exact median yields 0.0
    assert compute_robust_z(30000.0, 30000.0, 0.0, 0.0) == 0.0
    z_nonzero = compute_robust_z(45000.0, 30000.0, 0.0, 0.0)
    assert z_nonzero is not None and z_nonzero > 5.0


def test_populate_benchmarks_end_to_end(tmp_path: Path) -> None:
    """Populate fact_drg_benchmarks across 4 peer hospitals with commercial + cash separation."""
    db_file = tmp_path / "bench_test.duckdb"

    hosp_csv = tmp_path / "hosp.csv"
    hosp_csv.write_text(
        "\n".join(
            [
                "Facility ID,Facility Name,State,City/Town,Hospital Type,Hospital Ownership",
                "050001,Hospital Alpha,CA,Los Angeles,Acute Care Hospitals,Voluntary non-profit - Private",
                "050002,Hospital Beta,CA,San Diego,Acute Care Hospitals,Voluntary non-profit - Private",
                "050003,Hospital Gamma,CA,San Francisco,Acute Care Hospitals,Voluntary non-profit - Private",
                "050004,Hospital Delta,CA,Sacramento,Acute Care Hospitals,Voluntary non-profit - Private",
            ]
        ),
        encoding="utf-8",
    )
    load_hospital_general_info(hosp_csv, db_path=db_file)

    hcris_csv = tmp_path / "hcris.csv"
    hcris_csv.write_text(
        "\n".join(
            [
                "Provider CCN,CBSA,Wage Index,CCR,Teaching Status,Urban Rural,Beds,IME,DSH",
                "050001,31080,1.30,0.25,Major Teaching,urban,500,0.08,0.04",
                "050002,41740,1.25,0.25,Major Teaching,urban,420,0.05,0.02",
                "050003,41860,1.40,0.25,Major Teaching,urban,600,0.10,0.05",
                "050004,40900,1.20,0.25,Major Teaching,urban,350,0.03,0.02",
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
                "050001,CA,871,120,100000.0,22000.0,19500.0",
                "050002,CA,871,5,90000.0,20000.0,18000.0",
            ]
        ),
        encoding="utf-8",
    )
    load_medicare_provider_drg(medicare_csv, db_path=db_file, target_drgs={"871"})

    conn = get_connection(db_file)
    try:
        rows = [
            ("R1", "H_050001", "050001", "Hospital Alpha", 36000.0, 100000.0, 30000.0),
            ("R2", "H_050002", "050002", "Hospital Beta", 34000.0, 100000.0, 28000.0),
            ("R3", "H_050003", "050003", "Hospital Gamma", 38000.0, 100000.0, 31000.0),
            ("R4", "H_050004", "050004", "Hospital Delta", 85000.0, 120000.0, 35000.0),
        ]
        for rid, hid, ccn, hname, rate, gross, cash in rows:
            conn.execute(
                """
                INSERT INTO raw_mrf_drg (
                    raw_id, hospital_id, source_file_name, schema_version,
                    hospital_name_raw, provider_ccn_raw, code_type_raw, code_raw,
                    description_raw, payer_name_raw, plan_name_raw, setting_raw,
                    methodology_raw, standard_charge_dollar_raw, gross_charge_raw,
                    discounted_cash_price_raw, extra_attributes
                ) VALUES (?, ?, 'mrf.json', 'cms_v3_2026_json', ?, ?, 'MS-DRG', '871',
                          'Septicemia w MCC', 'Aetna', 'PPO', 'inpatient', 'case rate',
                          ?, ?, ?, '{"rate_type":"negotiated_dollar"}')
                """,
                [rid, hid, hname, ccn, rate, gross, cash],
            )
    finally:
        conn.close()

    audit_raw_mrf_drg(db_path=db_file)
    normalize_clean_rates(db_path=db_file)
    summary = populate_benchmarks(db_path=db_file, min_peer_group_size=3)

    assert summary.commercial_rows_benchmarked == 4
    assert summary.cash_rows_benchmarked == 4
    assert summary.total_benchmarks_written == 8
    assert summary.cms_actual_count == 2  # H_050001 commercial + cash (discharges=120 >= 11)
    assert summary.ipps_modeled_count == 6  # H_050002 (discharges=5 < 11), H_050003, H_050004

    conn = get_connection(db_file, read_only=True)
    try:
        comm_rows = conn.execute(
            """
            SELECT hospital_anon_id, peer_group_key, peer_group_size,
                   medicare_benchmark_source, pct_of_medicare, markup_over_cost,
                   wage_adj_dollars, wage_adjusted_peer_median, wage_adjusted_peer_mad,
                   pct_medicare_peer_median, overall_drg_median, peer_robust_z
            FROM v_public_drg_benchmarks
            WHERE rate_category = 'commercial'
            ORDER BY hospital_anon_id
            """
        ).fetchall()
        assert len(comm_rows) == 4
        # Hospital 001 uses CMS_ACTUAL = 19500 -> pct_of_medicare = 36000/19500*100 = 184.62; est_cost = 25000 -> markup = 1.44
        assert comm_rows[0][3] == "CMS_ACTUAL"
        assert comm_rows[0][4] == round(36000.0 / 19500.0 * 100.0, 2)
        assert comm_rows[0][5] == round(36000.0 / 25000.0, 4)
        # All 4 hospitals share CA|Acute Care Hospitals|Major Teaching|urban_large_300plus peer group
        assert all(r[2] == 4 for r in comm_rows)
        # Hospital 004 ($85,000) has a large positive peer_robust_z
        assert comm_rows[3][11] > 3.0

        cash_rows = conn.execute(
            "SELECT rate_category, wage_adjusted_peer_median FROM v_public_drg_benchmarks WHERE rate_category = 'cash'"
        ).fetchall()
        assert len(cash_rows) == 4
        # Cash peer median must remain distinct from commercial peer median
        assert cash_rows[0][1] < comm_rows[0][7]
    finally:
        conn.close()

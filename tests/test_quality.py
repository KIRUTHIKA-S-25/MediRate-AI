"""Tests for deterministic MRF quality validation, quarantine routing, and scorecard view."""

from __future__ import annotations

import json
from pathlib import Path

from src.acquisition.load_cms_reference import load_hospital_general_info, load_ipps_table5
from src.db.schema import get_connection
from src.quality.validator import audit_raw_mrf_drg


def _insert_raw_row(conn, raw_id: str, **overrides) -> None:
    defaults = {
        "raw_id": raw_id,
        "hospital_id": "H_050025",
        "source_file_name": "ucsd_2026.json",
        "schema_version": "cms_v3_2026_json",
        "hospital_name_raw": "UC San Diego Health",
        "provider_ccn_raw": "050025",
        "code_type_raw": "MS-DRG",
        "code_raw": "871",
        "description_raw": "Septicemia or Severe Sepsis w/o MV >96 Hours w MCC",
        "payer_name_raw": "Aetna",
        "plan_name_raw": "PPO",
        "billing_class_raw": "facility",
        "setting_raw": "inpatient",
        "methodology_raw": "case rate",
        "standard_charge_dollar_raw": 42000.0,
        "standard_charge_percentage_raw": None,
        "gross_charge_raw": 120000.0,
        "discounted_cash_price_raw": 45000.0,
        "estimated_amount_raw": 42000.0,
        "median_allowed_amount_raw": 39500.0,
        "allowed_p10_raw": 31000.0,
        "allowed_p90_raw": 48000.0,
        "claim_count_raw": 24,
        "effective_date_raw": "2026-01-15",
        "extra_attributes": json.dumps({"rate_type": "negotiated_dollar"}),
    }
    defaults.update(overrides)
    cols = list(defaults.keys())
    placeholders = ", ".join(["?"] * len(cols))
    conn.execute(
        f"INSERT INTO raw_mrf_drg ({', '.join(cols)}) VALUES ({placeholders})",
        [defaults[c] for c in cols],
    )


def test_quality_validator_rules_and_scorecard(tmp_path: Path) -> None:
    """Verify every quality rule routes bad rows to mrf_quarantine and updates scorecard."""
    db_file = tmp_path / "quality_test.duckdb"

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

    ipps_csv = tmp_path / "ipps.csv"
    ipps_csv.write_text(
        "\n".join(
            [
                "MS-DRG,MDC,TYPE,MS-DRG Title,Weights,Geometric mean LOS,Arithmetic mean LOS",
                "064,01,MED,INTRACRANIAL HEMORRHAGE OR CEREBRAL INFARCTION W MCC,1.9302,4.4,5.8",
                "871,18,MED,SEPTICEMIA OR SEVERE SEPSIS W/O MV >96 HOURS W MCC,1.9309,5.1,6.5",
            ]
        ),
        encoding="utf-8",
    )
    load_ipps_table5(ipps_csv, db_path=db_file)

    conn = get_connection(db_file)
    try:
        # 2 valid rows (including zero-padding check: "64" -> "064", and valid pct)
        _insert_raw_row(conn, "R_VALID_1", code_raw="64")
        _insert_raw_row(
            conn,
            "R_VALID_PCT",
            code_raw="871",
            standard_charge_dollar_raw=None,
            standard_charge_percentage_raw=65.0,
            methodology_raw="percent of charges",
            extra_attributes=json.dumps({"rate_type": "negotiated_pct"}),
        )

        # Ghost rates
        _insert_raw_row(conn, "R_GHOST_ZERO", standard_charge_dollar_raw=0.0)
        _insert_raw_row(conn, "R_GHOST_PENNY", standard_charge_dollar_raw=0.01)
        _insert_raw_row(conn, "R_GHOST_99999", standard_charge_dollar_raw=99999.0)
        _insert_raw_row(conn, "R_GHOST_999999", standard_charge_dollar_raw=999999.0)
        _insert_raw_row(conn, "R_GHOST_9999999", standard_charge_dollar_raw=9999999.0)
        _insert_raw_row(conn, "R_GHOST_999999999", standard_charge_dollar_raw=999999999.0)
        _insert_raw_row(conn, "R_GHOST_MILLION", standard_charge_dollar_raw=1000000.0)
        _insert_raw_row(
            conn,
            "R_GHOST_PCT_HIGH",
            standard_charge_dollar_raw=None,
            standard_charge_percentage_raw=250.0,
            extra_attributes=json.dumps({"rate_type": "negotiated_pct"}),
        )
        _insert_raw_row(
            conn,
            "R_GHOST_PCT_LOW",
            standard_charge_dollar_raw=None,
            standard_charge_percentage_raw=0.5,
            extra_attributes=json.dumps({"rate_type": "negotiated_pct"}),
        )

        # APR-DRG mix-ups -> APR_DRG_CONTAMINATION
        _insert_raw_row(conn, "R_APR_SUFFIX", code_raw="383-1")
        _insert_raw_row(conn, "R_APR_4DIGIT", code_raw="3834")
        _insert_raw_row(conn, "R_APR_TYPE", code_type_raw="APR-DRG", code_raw="720")
        _insert_raw_row(
            conn,
            "R_APR_DESC",
            code_type_raw="MS-DRG",
            code_raw="720",
            description_raw="Septicemia SOI 4 Extreme",
        )

        # Missing / ambiguous critical fields
        _insert_raw_row(conn, "R_MISS_PAYER", payer_name_raw="")
        _insert_raw_row(
            conn,
            "R_MISS_RATE_TYPE",
            methodology_raw="",
            extra_attributes=json.dumps({"rate_type": "other"}),
        )
        _insert_raw_row(
            conn,
            "R_MISS_VALUES",
            standard_charge_dollar_raw=None,
            standard_charge_percentage_raw=None,
        )
        _insert_raw_row(conn, "R_OUTPATIENT_DRG", setting_raw="outpatient")

        # 2026 paid-data integrity checks
        _insert_raw_row(conn, "R_BAD_P10", allowed_p10_raw=45000.0, median_allowed_amount_raw=39500.0)
        _insert_raw_row(conn, "R_BAD_P90", median_allowed_amount_raw=52000.0, allowed_p90_raw=48000.0)
        _insert_raw_row(conn, "R_BAD_CLAIMS", claim_count_raw=0)
    finally:
        conn.close()

    summary = audit_raw_mrf_drg(db_path=db_file, require_in_drg_reference=False)
    assert summary.total_audited == 22
    assert summary.clean_rows == 2
    assert summary.quarantined_rows == 20
    assert summary.quarantine_by_category["ghost_rate"] == 9
    assert summary.quarantine_by_category["apr_drg_mixup"] == 4
    assert summary.quarantine_by_category["missing_fields"] == 4
    assert summary.quarantine_by_category["paid_data_integrity"] == 3
    assert summary.quarantine_by_reason["APR_DRG_CONTAMINATION"] == 4

    conn = get_connection(db_file, read_only=True)
    try:
        clean_codes = sorted(
            r[0] for r in conn.execute("SELECT ms_drg FROM clean_mrf_drg").fetchall()
        )
        assert clean_codes == ["064", "871"]

        scorecard_cols = [
            row[0]
            for row in conn.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_name = 'v_data_quality_scorecard'
                """
            ).fetchall()
        ]
        assert "hospital_anon_id" in scorecard_cols
        assert "hospital_name" not in scorecard_cols
        assert "ccn" not in scorecard_cols

        sc = conn.execute(
            """
            SELECT hospital_anon_id, total_drg_rows, valid_rows,
                   pct_valid, pct_ghost_rates, pct_apr_drg_mixups,
                   pct_missing_fields, pct_with_2026_allowed
            FROM v_data_quality_scorecard
            """
        ).fetchone()
        assert sc[0] == "HOSP_001"
        assert sc[1] == 22
        assert sc[2] == 2
        assert sc[3] == round(100.0 * 2 / 22, 2)
        assert sc[4] == round(100.0 * 9 / 22, 2)
        assert sc[5] == round(100.0 * 4 / 22, 2)
        assert sc[6] == round(100.0 * 4 / 22, 2)
        assert sc[7] == 100.0
    finally:
        conn.close()

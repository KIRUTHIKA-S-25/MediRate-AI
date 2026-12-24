"""Tests for memory-bounded streaming MRF JSON/CSV parsers and DuckDB raw_mrf_drg loading."""

from __future__ import annotations

import json
from pathlib import Path

import pyarrow.parquet as pq

from src.acquisition.load_cms_reference import load_hospital_general_info
from src.db.schema import get_connection
from src.ingestion.common import is_drg_record
from src.ingestion.csv_streamer import stream_mrf_csv
from src.ingestion.json_streamer import stream_mrf_json
from src.ingestion.load_staging import ingest_mrf_file, load_parquet_to_duckdb
from src.ingestion.models import RawMRFRow


def test_raw_mrf_row_model_fields() -> None:
    """Verify canonical RawMRFRow fields and literals."""
    row = RawMRFRow(
        hospital_ccn="050025",
        source_file="test.json",
        schema_layout="cms_v3_2026_json",
        billing_code="871",
        billing_code_type="MS-DRG",
        description="Septicemia w MCC",
        setting="inpatient",
        payer_name="Aetna",
        plan_name="PPO",
        rate_type="negotiated_dollar",
        standard_charge_dollar=42000.0,
        median_allowed=38500.0,
        p10_allowed=31000.0,
        p90_allowed=46000.0,
        claim_count=42,
        additional_notes="Case rate contract",
    )
    assert row.billing_code == "871"
    assert row.rate_type == "negotiated_dollar"
    assert row.claim_count == 42


def test_is_drg_record_filters_non_drg_codes() -> None:
    """Ensure CPT/HCPCS/ICD codes are filtered out while MS-DRG/APR-DRG pass."""
    assert is_drg_record("MS-DRG", "871")
    assert is_drg_record("APR-DRG", "720")
    assert is_drg_record("", "MS-DRG 470")
    assert is_drg_record("", "291", "HEART FAILURE AND SHOCK W MCC", "inpatient")
    assert not is_drg_record("CPT", "99213")
    assert not is_drg_record("HCPCS", "J0129")
    assert not is_drg_record("RC", "0450")


def test_json_streamer_cms_v3_and_batch_parquet(tmp_path: Path) -> None:
    """Stream CMS v3 JSON with non-DRG filtering, 2026 allowed fields, and Parquet batching."""
    payload = {
        "hospital_name": "UC San Diego Health",
        "last_updated_on": "2026-01-15",
        "version": "3.0.0",
        "standard_charge_information": [
            {
                "description": "Office Visit Outpatient",
                "code_information": [{"code": "99213", "type": "CPT"}],
                "standard_charges": [
                    {
                        "setting": "outpatient",
                        "gross_charge": 350.0,
                        "payers_information": [
                            {
                                "payer_name": "Aetna",
                                "plan_name": "PPO",
                                "standard_charge_dollar": 180.0,
                                "methodology": "fee schedule",
                            }
                        ],
                    }
                ],
            },
            {
                "description": "Septicemia or Severe Sepsis w/o MV >96 Hours w MCC",
                "code_information": [{"code": "871", "type": "MS-DRG"}],
                "standard_charges": [
                    {
                        "setting": "inpatient",
                        "billing_class": "facility",
                        "gross_charge": 120000.0,
                        "discounted_cash": 45000.0,
                        "payers_information": [
                            {
                                "payer_name": "Aetna",
                                "plan_name": "Commercial PPO",
                                "standard_charge_dollar": 41250.0,
                                "methodology": "case rate",
                                "estimated_amount": 41250.0,
                                "median_amount": 39800.0,
                                "10th_percentile": 32000.0,
                                "90th_percentile": 47000.0,
                                "count": 28,
                            },
                            {
                                "payer_name": "BlueCross",
                                "plan_name": "HMO",
                                "standard_charge_percentage": 45.0,
                                "methodology": "percent of total billed charges",
                            },
                        ],
                    }
                ],
            },
        ],
    }
    json_path = tmp_path / "ucsd_mrf.json"
    json_path.write_text(json.dumps(payload), encoding="utf-8")

    staging = tmp_path / "staging"
    # Force batch_size=2 to test multi-part Parquet flushing
    diag = stream_mrf_json(json_path, staging_dir=staging, hospital_ccn="050025", batch_size=2)
    assert diag.schema_layout == "cms_v3_2026_json"
    assert diag.rows_scanned == 2
    # 1 gross + 1 cash + 2 payers = 4 DRG rows (CPT 99213 filtered out)
    assert diag.drg_rows_extracted == 4
    assert len(diag.parquet_files_written) == 2
    assert diag.peak_rss_mb < 500.0

    rows = pq.read_table(staging).to_pylist()
    assert len(rows) == 4
    assert {r["rate_type"] for r in rows} == {"gross", "cash", "negotiated_dollar", "negotiated_pct"}
    aetna_row = next(r for r in rows if r["payer_name"] == "Aetna")
    assert aetna_row["median_allowed"] == 39800.0
    assert aetna_row["p10_allowed"] == 32000.0
    assert aetna_row["p90_allowed"] == 47000.0
    assert aetna_row["claim_count"] == 28


def test_json_streamer_legacy_array(tmp_path: Path) -> None:
    """Support legacy top-level JSON array MRF layout."""
    legacy_payload = [
        {
            "billing_code": "470",
            "billing_code_type": "MS-DRG",
            "description": "Major Hip and Knee Joint Replacement w/o MCC",
            "setting": "inpatient",
            "payer_name": "Cigna",
            "plan_name": "Open Access",
            "negotiated_rate": 29500.0,
            "methodology": "per diem",
        },
        {
            "billing_code": "99214",
            "billing_code_type": "CPT",
            "description": "Established patient visit",
            "setting": "outpatient",
            "payer_name": "Cigna",
            "negotiated_rate": 220.0,
        },
    ]
    json_path = tmp_path / "legacy.json"
    json_path.write_text(json.dumps(legacy_payload), encoding="utf-8")

    staging = tmp_path / "staging_legacy"
    diag = stream_mrf_json(json_path, staging_dir=staging, hospital_ccn="450358")
    assert diag.schema_layout == "legacy_json_array"
    assert diag.rows_scanned == 2
    assert diag.drg_rows_extracted == 1
    rows = pq.read_table(staging).to_pylist()
    assert rows[0]["rate_type"] == "per_diem"
    assert rows[0]["standard_charge_dollar"] == 29500.0


def test_csv_streamer_wide_with_cms_metadata_banner(tmp_path: Path) -> None:
    """Auto-detect 2-row CMS metadata banner and unpivot wide multi-payer CSV columns."""
    csv_content = "\n".join(
        [
            "hospital_name,last_updated_on,version,hospital_location",
            "Houston Methodist Hospital,2026-01-10,2.0.0,Houston TX",
            (
                "description,code|1,code|1|type,setting,billing_class,"
                "standard_charge|gross,standard_charge|discounted_cash,"
                "standard_charge|Aetna|PPO|negotiated_dollar,standard_charge|Aetna|PPO|methodology,"
                "standard_charge|Aetna|PPO|median_amount,standard_charge|Aetna|PPO|10th_percentile,"
                "standard_charge|Aetna|PPO|90th_percentile,standard_charge|Aetna|PPO|count,"
                "standard_charge|United|Choice|negotiated_percentage,standard_charge|United|Choice|methodology"
            ),
            (
                "Heart Failure and Shock w MCC,291,MS-DRG,inpatient,facility,"
                "90000,32000,28500,case rate,27000,21000,34000,19,52,percent of charges"
            ),
            (
                "Routine Chest X-Ray,71046,CPT,outpatient,facility,"
                "500,200,140,fee schedule,130,110,160,120,,"
            ),
        ]
    )
    csv_path = tmp_path / "houston_wide.csv"
    csv_path.write_text(csv_content, encoding="utf-8")

    staging = tmp_path / "staging_wide"
    diag = stream_mrf_csv(csv_path, staging_dir=staging, hospital_ccn="450358")
    assert diag.schema_layout == "cms_v2_wide_csv"
    assert diag.hospital_name == "Houston Methodist Hospital"
    assert diag.rows_scanned == 2
    # 1 gross + 1 cash + Aetna + United = 4 DRG rows (CPT filtered out)
    assert diag.drg_rows_extracted == 4
    assert diag.peak_rss_mb < 500.0

    rows = pq.read_table(staging).to_pylist()
    assert len(rows) == 4
    united = next(r for r in rows if r["payer_name"] == "United")
    assert united["rate_type"] == "negotiated_pct"
    assert united["standard_charge_percentage"] == 52.0
    assert united["gross_charge"] == 90000.0


def test_csv_streamer_tall_and_load_into_duckdb(tmp_path: Path) -> None:
    """Stream tall CMS CSV and load Parquet staging into DuckDB raw_mrf_drg."""
    db_file = tmp_path / "ingest_test.duckdb"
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

    tall_csv = tmp_path / "tall_mrf.csv"
    tall_csv.write_text(
        "\n".join(
            [
                "description,code|1,code|1|type,setting,payer_name,plan_name,standard_charge|negotiated_dollar,standard_charge|methodology,standard_charge|gross,median_amount,10th_percentile,90th_percentile,count",
                "Intracranial Hemorrhage w MCC,064,MS-DRG,inpatient,BlueCross,PPO,54000,case rate,140000,51500,42000,61000,14",
                "Appendectomy CPT,44970,CPT,inpatient,BlueCross,PPO,15000,case rate,40000,14000,11000,17000,30",
            ]
        ),
        encoding="utf-8",
    )
    diag, loaded = ingest_mrf_file(
        tall_csv,
        db_path=db_file,
        staging_dir=tmp_path / "staging_tall",
        hospital_ccn="050025",
        source_url="https://example.org/tall_mrf.csv",
    )
    assert diag.schema_layout == "generic_tall_csv"
    assert diag.drg_rows_extracted == 1
    assert loaded == 1

    # Re-loading same Parquet replaces cleanly without duplicating rows
    reloaded = load_parquet_to_duckdb(
        [Path(p) for p in diag.parquet_files_written],
        db_path=db_file,
    )
    assert reloaded == 1

    conn = get_connection(db_file, read_only=True)
    try:
        row = conn.execute(
            """
            SELECT hospital_id, provider_ccn_raw, code_raw, payer_name_raw,
                   standard_charge_dollar_raw, median_allowed_amount_raw, claim_count_raw, schema_version
            FROM raw_mrf_drg
            """
        ).fetchone()
        assert row == (
            "H_050025",
            "050025",
            "064",
            "BlueCross",
            54000.0,
            51500.0,
            14,
            "generic_tall_csv",
        )
    finally:
        conn.close()

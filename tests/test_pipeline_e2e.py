"""End-to-end pipeline test (ingestion -> quarantine -> normalization -> benchmark -> anomaly -> export) & privacy audit."""

from __future__ import annotations

import json
from pathlib import Path

from src.acquisition.load_cms_reference import (
    load_hcris_and_impact,
    load_hospital_general_info,
    load_ipps_table5,
    load_medicare_provider_drg,
)
from src.anomalies.detector import detect_anomalies
from src.anomalies.explainer import LEAD_DISCLAIMER
from src.benchmarks.compute_benchmarks import populate_benchmarks
from src.dashboard.data_access import export_anonymized_findings
from src.dashboard.generate_presentation import generate_presentation_outline
from src.db.schema import PUBLIC_VIEW_NAMES, get_connection
from src.ingestion.load_staging import ingest_mrf_file
from src.normalization.normalize_rates import normalize_clean_rates
from src.quality.validator import audit_raw_mrf_drg


def test_full_pipeline_e2e_and_privacy_audit(tmp_path: Path) -> None:
    """
    Exercise wide CSV, tall CSV, and nested JSON MRFs with deliberate edge cases
    through the entire pipeline into a temporary DuckDB, asserting exact counts,
    $/case math, anomaly flags, explanations, and zero real-name/CCN leakage.
    """
    db_file = tmp_path / "e2e_medirate.duckdb"
    staging_dir = tmp_path / "parquet_staging"

    secret_hospitals = [
        ("050901", "Confidential Bay Medical Center"),
        ("050902", "Confidential Coast Hospital"),
        ("050903", "Confidential Valley General"),
        ("050904", "Confidential Summit Health"),
    ]

    # 1. Load CMS reference tables
    hosp_csv = tmp_path / "cms_hosp.csv"
    hosp_csv.write_text(
        "\n".join(
            ["Facility ID,Facility Name,Address,City/Town,State,ZIP Code,Hospital Type,Hospital Ownership,Hospital overall rating,Emergency Services"]
            + [
                f"{ccn},{name},100 Oak St,Los Angeles,CA,90001,Acute Care Hospitals,Voluntary non-profit - Private,5,Yes"
                for ccn, name in secret_hospitals
            ]
        ),
        encoding="utf-8",
    )
    assert load_hospital_general_info(hosp_csv, db_path=db_file) == 4

    hcris_csv = tmp_path / "cms_hcris.csv"
    hcris_csv.write_text(
        "\n".join(
            ["Provider CCN,CBSA,Wage Index,CCR,Teaching Status,Urban Rural,Beds"]
            + [f"{ccn},31080,1.0,0.25,Major Teaching,urban,450" for ccn, _ in secret_hospitals]
        ),
        encoding="utf-8",
    )
    assert load_hcris_and_impact(hcris_csv, db_path=db_file) == 4

    ipps_csv = tmp_path / "cms_ipps.csv"
    ipps_csv.write_text(
        "\n".join(
            [
                "MS-DRG,MDC,TYPE,MS-DRG Title,Weights,Geometric mean LOS,Arithmetic mean LOS",
                "871,18,MED,SEPTICEMIA OR SEVERE SEPSIS W/O MV >96 HOURS W MCC,1.9309,5.1,6.5",
                "872,18,MED,SEPTICEMIA OR SEVERE SEPSIS W/O MV >96 HOURS W/O MCC,1.0281,3.5,4.3",
                "470,08,SURG,MAJOR HIP AND KNEE JOINT REPLACEMENT W/O MCC,1.8942,1.6,2.0",
                "291,05,MED,HEART FAILURE AND SHOCK W MCC,1.2695,4.1,5.2",
                "064,01,MED,INTRACRANIAL HEMORRHAGE OR CEREBRAL INFARCTION W MCC,1.9302,4.4,5.8",
            ]
        ),
        encoding="utf-8",
    )
    assert load_ipps_table5(ipps_csv, db_path=db_file) == 5

    medicare_csv = tmp_path / "cms_medicare.csv"
    medicare_csv.write_text(
        "\n".join(
            [
                "Rndrng_Prvdr_CCN,Rndrng_Prvdr_State_Abrvtn,DRG_Cd,Tot_Dschrgs,Avg_Submtd_Cvrd_Chrg,Avg_Tot_Pymt_Amt,Avg_Mdcr_Pymt_Amt",
                "050901,CA,871,150,110000.0,22000.0,19500.0",
                "050902,CA,871,120,105000.0,21000.0,19000.0",
                "050903,CA,871,110,100000.0,20500.0,18500.0",
                "050904,CA,871,95,125000.0,23000.0,20000.0",
            ]
        ),
        encoding="utf-8",
    )
    load_medicare_provider_drg(medicare_csv, db_path=db_file, target_drgs={"871"})

    # 2. Build synthetic MRFs:
    # A) Wide CMS v2.0 CSV (H_050901) with 2-row banner:
    #    - DRG 871: gross=100000, cash=24000, Aetna case rate=35000 (clean), BlueCross per diem=7000 (clean -> 7000*5.1=35700),
    #               Cigna pct=36% (clean -> 0.36*100000=36000), United dollar=0 (ghost!)
    #    - DRG 872: Aetna case rate=44000 -> severity inversion vs 871 ($35,000 < $44,000)!
    #    - APR-DRG 383-4 disguised as MS-DRG -> APR_DRG_CONTAMINATION!
    wide_csv = tmp_path / "hosp1_wide.csv"
    wide_csv.write_text(
        "\n".join(
            [
                "hospital_name,last_updated_on,version,hospital_location",
                f"{secret_hospitals[0][1]},2026-02-01,2.0.0,Los Angeles CA",
                (
                    "description,code|1,code|1|type,setting,billing_class,"
                    "standard_charge|gross,standard_charge|discounted_cash,"
                    "standard_charge|Aetna|PPO|negotiated_dollar,standard_charge|Aetna|PPO|methodology,"
                    "standard_charge|Aetna|PPO|median_amount,standard_charge|Aetna|PPO|10th_percentile,"
                    "standard_charge|Aetna|PPO|90th_percentile,standard_charge|Aetna|PPO|count,"
                    "standard_charge|BlueCross|HMO|negotiated_dollar,standard_charge|BlueCross|HMO|methodology,"
                    "standard_charge|Cigna|POS|negotiated_percentage,standard_charge|Cigna|POS|methodology,"
                    "standard_charge|United|Choice|negotiated_dollar,standard_charge|United|Choice|methodology"
                ),
                (
                    "Septicemia w MCC,871,MS-DRG,inpatient,facility,"
                    "100000,24000,"
                    "35000,case rate,34500,28000,41000,22,"
                    "7000,per diem,"
                    "36,percent of charges,"
                    "0,case rate"
                ),
                (
                    "Septicemia w/o MCC,872,MS-DRG,inpatient,facility,"
                    "90000,21000,"
                    "44000,case rate,43000,36000,49000,15,"
                    ",,"
                    ",,"
                    ","
                ),
                (
                    "Cellulitis SOI 4,383-4,MS-DRG,inpatient,facility,"
                    "55000,15000,"
                    "21000,case rate,,,,,"
                    ",,"
                    ",,"
                    ","
                ),
            ]
        ),
        encoding="utf-8",
    )

    # B) Tall CMS v2.0 CSV (H_050902 & H_050903):
    #    - H_050902 DRG 871: valid case rate=35500 + wide 2026 p90/p10 spread (12000 -> 50000, ratio=4.17, claims=18 -> STOP_LOSS_DISPERSION)
    #    - H_050902 DRG 871: ghost rate $0.01 (Humana)
    #    - H_050902 DRG 871: invalid 2026 p10 > median (p10=45000, median=32000) (Molina)
    tall_csv_2 = tmp_path / "hosp2_tall.csv"
    tall_csv_2.write_text(
        "\n".join(
            [
                "description,code|1,code|1|type,setting,payer_name,plan_name,standard_charge|negotiated_dollar,standard_charge|methodology,standard_charge|gross,standard_charge|discounted_cash,median_amount,10th_percentile,90th_percentile,count",
                "Septicemia w MCC,871,MS-DRG,inpatient,Aetna,PPO,35500,case rate,100000,25000,34000,12000,50000,18",
                "Septicemia w MCC,871,MS-DRG,inpatient,Humana,PPO,0.01,case rate,100000,25000,,,,",
                "Septicemia w MCC,871,MS-DRG,inpatient,Molina,HMO,34000,case rate,100000,25000,32000,45000,55000,14",
            ]
        ),
        encoding="utf-8",
    )

    tall_csv_3 = tmp_path / "hosp3_tall.csv"
    tall_csv_3.write_text(
        "\n".join(
            [
                "description,code|1,code|1|type,setting,payer_name,plan_name,standard_charge|negotiated_dollar,standard_charge|methodology,standard_charge|gross,standard_charge|discounted_cash,median_amount,10th_percentile,90th_percentile,count",
                "Septicemia w MCC,871,MS-DRG,inpatient,Aetna,PPO,36000,case rate,100000,25500,35000,29000,42000,21",
            ]
        ),
        encoding="utf-8",
    )

    # C) Nested CMS v3 JSON (H_050904):
    #    - DRG 871: gross=100000, cash=26000, Aetna extreme high outlier $120,000, Kaiser ghost rate 9999999
    json_4 = tmp_path / "hosp4_mrf.json"
    json_4.write_text(
        json.dumps(
            {
                "hospital_name": secret_hospitals[3][1],
                "last_updated_on": "2026-02-01",
                "version": "3.0.0",
                "standard_charge_information": [
                    {
                        "description": "Septicemia w MCC",
                        "code_information": [{"code": "871", "type": "MS-DRG"}],
                        "standard_charges": [
                            {
                                "setting": "inpatient",
                                "gross_charge": 100000.0,
                                "discounted_cash": 26000.0,
                                "payers_information": [
                                    {
                                        "payer_name": "Aetna",
                                        "plan_name": "PPO",
                                        "standard_charge_dollar": 120000.0,
                                        "methodology": "case rate",
                                        "median_amount": 118000.0,
                                        "10th_percentile": 95000.0,
                                        "90th_percentile": 135000.0,
                                        "count": 19,
                                    },
                                    {
                                        "payer_name": "Kaiser",
                                        "plan_name": "HMO",
                                        "standard_charge_dollar": 9999999.0,
                                        "methodology": "case rate",
                                    },
                                ],
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    # 3. Stream ingest all 4 MRF files -> Parquet -> DuckDB raw_mrf_drg
    d1, l1 = ingest_mrf_file(wide_csv, db_path=db_file, staging_dir=staging_dir, hospital_ccn="050901")
    d2, l2 = ingest_mrf_file(tall_csv_2, db_path=db_file, staging_dir=staging_dir, hospital_ccn="050902")
    d3, l3 = ingest_mrf_file(tall_csv_3, db_path=db_file, staging_dir=staging_dir, hospital_ccn="050903")
    d4, l4 = ingest_mrf_file(json_4, db_path=db_file, staging_dir=staging_dir, hospital_ccn="050904")
    assert d1.schema_layout == "cms_v2_wide_csv"
    assert d2.schema_layout == "generic_tall_csv"
    assert d4.schema_layout == "cms_v3_2026_json"
    assert l1 + l2 + l3 + l4 == 20

    # 4. Run Quality Audit
    q_summary = audit_raw_mrf_drg(db_path=db_file)
    # Quarantined:
    # - hosp1 United $0 (ghost_rate)
    # - hosp1 APR-DRG 383-4 gross, cash, Aetna (3 rows -> APR_DRG_CONTAMINATION)
    # - hosp2 Humana $0.01 (ghost_rate)
    # - hosp2 Molina p10 > median (paid_data_integrity)
    # - hosp4 Kaiser 9999999 (ghost_rate)
    assert q_summary.total_audited == 20
    assert q_summary.quarantined_rows == 7
    assert q_summary.clean_rows == 13
    assert q_summary.quarantine_by_category["ghost_rate"] == 3
    assert q_summary.quarantine_by_category["apr_drg_mixup"] == 3
    assert q_summary.quarantine_by_category["paid_data_integrity"] == 1
    assert q_summary.quarantine_by_reason["APR_DRG_CONTAMINATION"] == 3

    # 5. Run $/Case Normalization
    n_summary = normalize_clean_rates(db_path=db_file)
    # Negotiated clean rows: hosp1 (871 Aetna case, 871 BlueCross per_diem, 871 Cigna pct, 872 Aetna case),
    # hosp2 (871 Aetna case), hosp3 (871 Aetna case), hosp4 (871 Aetna case) => 7 normalized rows
    # (the remaining 4 clean rows are gross/cash rows for hosp1 & hosp4)
    assert n_summary.normalized_rows_written == 7
    assert n_summary.quarantined_unconvertible == 0
    assert n_summary.by_conversion_method == {
        "CASE_RATE": 5,
        "PER_DIEM_X_GMLOS": 1,
        "PCT_OF_CHARGES": 1,
    }

    conn = get_connection(db_file, read_only=True)
    try:
        rates_by_payer = {
            (r[0], r[1], r[2]): (r[3], r[4])
            for r in conn.execute(
                """
                SELECT h.hospital_anon_id, f.ms_drg, f.payer_name,
                       f.normalized_dollars_per_case, f.conversion_method
                FROM fact_drg_rates_normalized f
                JOIN dim_hospitals h ON f.hospital_id = h.hospital_id
                """
            ).fetchall()
        }
        assert rates_by_payer[("HOSP_001", "871", "Aetna")] == (35000.0, "CASE_RATE")
        assert rates_by_payer[("HOSP_001", "871", "BlueCross")] == (35700.0, "PER_DIEM_X_GMLOS")
        assert rates_by_payer[("HOSP_001", "871", "Cigna")] == (36000.0, "PCT_OF_CHARGES")
        assert rates_by_payer[("HOSP_001", "872", "Aetna")] == (44000.0, "CASE_RATE")
        assert rates_by_payer[("HOSP_004", "871", "Aetna")] == (120000.0, "CASE_RATE")
    finally:
        conn.close()

    # 6. Run Benchmarks & Anomaly Detection
    bm_summary = populate_benchmarks(db_path=db_file, min_peer_group_size=3)
    assert bm_summary.commercial_rows_benchmarked == 7
    assert bm_summary.cash_rows_benchmarked == 5

    anom_summary = detect_anomalies(db_path=db_file, contamination=0.25)
    assert "DRG_SEVERITY_INVERSION" in anom_summary.by_anomaly_type
    assert "STOP_LOSS_DISPERSION" in anom_summary.by_anomaly_type
    assert "PEER_RATE_OUTLIER_HIGH" in anom_summary.by_anomaly_type
    assert "NEGOTIATED_EXCEEDS_GROSS" in anom_summary.by_anomaly_type  # $120k > $100k gross on HOSP_004

    # 7. Export anonymized reports & presentation outline, then audit ALL public views + exports for zero leakage
    reports_dir = tmp_path / "reports"
    md_path, csv_path = export_anonymized_findings(db_file, reports_dir=reports_dir)
    pres_path = generate_presentation_outline(
        db_file,
        output_path=reports_dir / "PRESENTATION_OUTLINE.md",
    )

    artifacts_text = "\n".join(
        [
            md_path.read_text(encoding="utf-8"),
            csv_path.read_text(encoding="utf-8"),
            pres_path.read_text(encoding="utf-8"),
        ]
    )
    assert LEAD_DISCLAIMER in md_path.read_text(encoding="utf-8")
    assert LEAD_DISCLAIMER in pres_path.read_text(encoding="utf-8")

    conn = get_connection(db_file, read_only=True)
    try:
        for view_name in list(PUBLIC_VIEW_NAMES) + ["v_data_quality_scorecard"]:
            view_rows = conn.execute(f"SELECT * FROM {view_name}").fetchall()
            view_text = " ".join(str(cell) for row in view_rows for cell in row)
            for ccn, name in secret_hospitals:
                assert ccn not in view_text, f"CCN {ccn} leaked in {view_name}"
                assert name not in view_text, f"Name {name} leaked in {view_name}"
    finally:
        conn.close()

    for ccn, name in secret_hospitals:
        assert ccn not in artifacts_text, f"CCN {ccn} leaked in exported reports"
        assert name not in artifacts_text, f"Name {name} leaked in exported reports"


def test_generated_presentation_outline_has_five_sections() -> None:
    """Verify reports/PRESENTATION_OUTLINE.md covers all 5 judging criteria."""
    outline_path = Path("reports/PRESENTATION_OUTLINE.md")
    assert outline_path.exists()
    text = outline_path.read_text(encoding="utf-8")
    for heading in (
        "1. Cohort Rationale",
        "2. Streaming Ingestion & Data Quality Engineering",
        "3. $/Case Normalization & Peer Benchmarking Methodology",
        "4. Top-DRG Insights",
        "5. Investigation Next Steps",
    ):
        assert heading in text
    assert LEAD_DISCLAIMER in text

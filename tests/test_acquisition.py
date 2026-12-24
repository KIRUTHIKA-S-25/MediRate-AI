"""Tests for cohort curation, CMS reference loading, MRF downloading, and rationale docs."""

from __future__ import annotations

import hashlib
from pathlib import Path
import httpx

from src.acquisition.curate_cohort import (
    DEFAULT_MANIFEST_PATH,
    MANIFEST_COLUMNS,
    curate_hospital_cohort,
    read_manifest_csv,
)
from src.acquisition.download_mrfs import (
    download_from_manifest,
    stream_download_file,
)
from src.acquisition.generate_rationale import (
    DEFAULT_RATIONALE_PATH,
    generate_selection_rationale,
)
from src.acquisition.load_cms_reference import (
    derive_severity_tier,
    load_hcris_and_impact,
    load_hospital_general_info,
    load_ipps_table5,
    load_medicare_provider_drg,
)
from src.db.schema import get_connection


def test_curated_manifest_and_rationale() -> None:
    """Verify config/hospitals_manifest.csv and docs/SELECTION_RATIONALE.md meet cohort rules."""
    assert DEFAULT_MANIFEST_PATH.exists()
    header = DEFAULT_MANIFEST_PATH.read_text(encoding="utf-8").splitlines()[0].split(",")
    assert tuple(header) == MANIFEST_COLUMNS

    hospitals = read_manifest_csv(DEFAULT_MANIFEST_PATH)
    assert 15 <= len(hospitals) <= 25
    assert {h.state for h in hospitals} == {"CA", "TX"}
    assert {h.selection_bucket for h in hospitals} == {
        "academic_teaching",
        "large_nonprofit",
        "for_profit",
        "rural_community",
    }

    assert DEFAULT_RATIONALE_PATH.exists()
    rationale = DEFAULT_RATIONALE_PATH.read_text(encoding="utf-8")
    for code in ("871", "470", "291", "064"):
        assert code in rationale


def test_curate_hospital_cohort_excludes_va_and_validates_bounds() -> None:
    """Ensure cohort curation filters out federal VA hospitals and balances buckets."""
    records = []
    for idx in range(1, 12):
        records.append(
            {
                "facility_id": f"0500{idx:02d}",
                "facility_name": f"University Medical Center {idx}" if idx <= 3 else f"Valley Community {idx}",
                "state": "CA",
                "citytown": "Los Angeles",
                "hospital_type": "Acute Care Hospitals",
                "hospital_ownership": "Proprietary" if idx in (4, 5) else "Voluntary non-profit - Private",
                "emergency_services": "Yes",
                "hospital_overall_rating": "5",
            }
        )
        records.append(
            {
                "facility_id": f"4500{idx:02d}",
                "facility_name": f"UT Southwestern Hospital {idx}" if idx <= 3 else f"Rural District {idx}",
                "state": "TX",
                "citytown": "Dallas",
                "hospital_type": "Critical Access Hospitals" if idx >= 9 else "Acute Care Hospitals",
                "hospital_ownership": "Proprietary" if idx in (4, 5) else "Government - Hospital District or Authority",
                "emergency_services": "Yes",
                "hospital_overall_rating": "4",
            }
        )
    records.append(
        {
            "facility_id": "05025F",
            "facility_name": "VA Central California",
            "state": "CA",
            "citytown": "Fresno",
            "hospital_type": "Acute Care - Veterans Administration",
            "hospital_ownership": "Veterans Health Administration",
            "emergency_services": "Yes",
            "hospital_overall_rating": "5",
        }
    )

    cohort = curate_hospital_cohort(records, states=("CA", "TX"), target_total=16)
    assert len(cohort) == 16
    assert all(h.ccn != "05025F" for h in cohort)
    assert {h.state for h in cohort} == {"CA", "TX"}


def test_derive_severity_tier_ordering() -> None:
    """Verify MCC > CC > Without CC/MCC severity derivation."""
    tier_mcc, rank_mcc = derive_severity_tier("SEPTICEMIA OR SEVERE SEPSIS W/O MV >96 HOURS W MCC")
    tier_cc, rank_cc = derive_severity_tier("HEART FAILURE AND SHOCK W CC")
    tier_wo, rank_wo = derive_severity_tier("HEART FAILURE AND SHOCK W/O CC/MCC")
    assert (tier_mcc, rank_mcc) == ("MCC", 3)
    assert (tier_cc, rank_cc) == ("CC", 2)
    assert (tier_wo, rank_wo) == ("Without CC/MCC", 1)
    assert rank_mcc > rank_cc > rank_wo


def test_load_all_cms_references_into_duckdb(tmp_path: Path) -> None:
    """Verify IPPS Table 5, Hospital Info, HCRIS/Impact, and Medicare Inpatient loading."""
    db_file = tmp_path / "cms_ref.duckdb"

    ipps_csv = tmp_path / "ipps_table5.csv"
    ipps_csv.write_text(
        "\n".join(
            [
                "MS-DRG,MDC,TYPE,MS-DRG Title,Weights,Geometric mean LOS,Arithmetic mean LOS",
                "871,18,MED,SEPTICEMIA OR SEVERE SEPSIS W/O MV >96 HOURS W MCC,1.9309,5.1,6.5",
                "872,18,MED,SEPTICEMIA OR SEVERE SEPSIS W/O MV >96 HOURS W/O MCC,1.0281,3.5,4.3",
                "291,05,MED,HEART FAILURE AND SHOCK W MCC,1.2695,4.1,5.2",
                "292,05,MED,HEART FAILURE AND SHOCK W CC,0.8588,3.2,4.0",
                "293,05,MED,HEART FAILURE AND SHOCK W/O CC/MCC,0.6148,2.3,2.8",
            ]
        ),
        encoding="utf-8",
    )
    assert load_ipps_table5(ipps_csv, db_path=db_file) == 5

    hosp_csv = tmp_path / "hosp_info.csv"
    hosp_csv.write_text(
        "\n".join(
            [
                "Facility ID,Facility Name,Address,City/Town,State,ZIP Code,Hospital Type,Hospital Ownership,Hospital overall rating,Emergency Services",
                "050025,UC San Diego Health,200 W Arbor Dr,San Diego,CA,92103,Acute Care Hospitals,Voluntary non-profit - Other,5,Yes",
                "450358,Houston Methodist Hospital,6565 Fannin St,Houston,TX,77030,Acute Care Hospitals,Voluntary non-profit - Private,5,Yes",
                "100001,Jackson Memorial Hospital,1611 NW 12th Ave,Miami,FL,33136,Acute Care Hospitals,Government - Local,3,Yes",
            ]
        ),
        encoding="utf-8",
    )
    assert load_hospital_general_info(hosp_csv, db_path=db_file, states={"CA", "TX"}) == 2

    hcris_csv = tmp_path / "hcris_impact.csv"
    hcris_csv.write_text(
        "\n".join(
            [
                "Provider CCN,CBSA,CBSA Name,Wage Index,Total Costs,Total Charges,IRB,Beds",
                "050025,41740,San Diego-Chula Vista-Carlsbad CA,1.3842,500000000,2000000000,0.38,808",
                "450358,26420,Houston-The Woodlands-Sugar Land TX,1.0125,800000000,3200000000,0.18,907",
            ]
        ),
        encoding="utf-8",
    )
    assert load_hcris_and_impact(hcris_csv, db_path=db_file) == 2

    medicare_csv = tmp_path / "medicare_inpatient.csv"
    medicare_csv.write_text(
        "\n".join(
            [
                "Rndrng_Prvdr_CCN,Rndrng_Prvdr_State_Abrvtn,DRG_Cd,Tot_Dschrgs,Avg_Submtd_Cvrd_Chrg,Avg_Tot_Pymt_Amt,Avg_Mdcr_Pymt_Amt",
                "050025,CA,871,240,115000.0,26500.0,24200.0",
                "450358,TX,871,310,98000.0,19800.0,17900.0",
                "100001,FL,999,50,40000.0,8000.0,7000.0",
            ]
        ),
        encoding="utf-8",
    )
    summary = load_medicare_provider_drg(
        medicare_csv,
        db_path=db_file,
        states={"CA", "TX"},
        ccns={"050025", "450358"},
        target_drgs={"871"},
        top_n_national_drgs=1,
    )
    assert summary["rows_loaded"] == 2
    assert "871" in summary["national_top_drgs_by_volume"]

    conn = get_connection(db_file, read_only=True)
    try:
        drgs = conn.execute(
            "SELECT ms_drg, severity_family, severity_tier, severity_rank FROM dim_drg_reference ORDER BY ms_drg"
        ).fetchall()
        assert ("291", "291-293", "MCC", 3) in drgs
        assert ("292", "291-293", "CC", 2) in drgs
        assert ("293", "291-293", "Without CC/MCC", 1) in drgs
        assert ("871", "871-872", "MCC", 3) in drgs

        pub_hospitals = conn.execute(
            "SELECT hospital_anon_id, state, teaching_status, wage_index, ccr, overall_rating, emergency_services FROM v_public_hospitals ORDER BY hospital_anon_id"
        ).fetchall()
        assert len(pub_hospitals) == 2
        assert pub_hospitals[0][0] == "HOSP_001"
        assert pub_hospitals[0][2] == "Major Teaching"
        assert pub_hospitals[0][4] == 0.25
        assert pub_hospitals[0][5] == 5
        assert pub_hospitals[0][6] is True

        pub_medicare = conn.execute(
            "SELECT hospital_anon_id, ms_drg, discharges, avg_medicare_payments FROM v_public_medicare_peer_drg ORDER BY hospital_anon_id"
        ).fetchall()
        assert len(pub_medicare) == 2
    finally:
        conn.close()


def test_streaming_download_resume_retry_and_block(tmp_path: Path) -> None:
    """Verify streaming HTTP download with resume, retry, SHA-256, and 403 block handling."""
    payload = b'{"hospital_name":"Demo","standard_charge_information":[{"code":"871"}]}'
    expected_sha = hashlib.sha256(payload).hexdigest()
    attempts = {"retry": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ok.json":
            return httpx.Response(
                200,
                content=payload,
                headers={"Content-Length": str(len(payload))},
            )
        if request.url.path == "/resume.json":
            range_hdr = request.headers.get("Range", "")
            assert range_hdr.startswith("bytes=")
            offset = int(range_hdr.split("=")[1].rstrip("-"))
            tail = payload[offset:]
            return httpx.Response(
                206,
                content=tail,
                headers={
                    "Content-Length": str(len(tail)),
                    "Content-Range": f"bytes {offset}-{len(payload) - 1}/{len(payload)}",
                },
            )
        if request.url.path == "/flaky.json":
            attempts["retry"] += 1
            if attempts["retry"] == 1:
                return httpx.Response(503, text="Service Unavailable")
            return httpx.Response(
                200,
                content=payload,
                headers={"Content-Length": str(len(payload))},
            )
        if request.url.path == "/blocked.json":
            return httpx.Response(403, text="Access Denied")
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        # 1. Clean download
        dest1 = tmp_path / "ok.json"
        r1 = stream_download_file("https://example.org/ok.json", dest1, ccn="050025", client=client)
        assert r1.status == "downloaded"
        assert r1.sha256 == expected_sha
        assert r1.content_length == len(payload)

        # 2. Resume download from .part
        dest2 = tmp_path / "resume.json"
        dest2.with_name("resume.json.part").write_bytes(payload[:20])
        r2 = stream_download_file("https://example.org/resume.json", dest2, ccn="050025", client=client)
        assert r2.status == "resumed"
        assert r2.sha256 == expected_sha
        assert dest2.read_bytes() == payload

        # 3. Retry after 503
        dest3 = tmp_path / "flaky.json"
        r3 = stream_download_file(
            "https://example.org/flaky.json",
            dest3,
            ccn="050025",
            backoff_seconds=0.01,
            client=client,
        )
        assert r3.status == "downloaded"
        assert r3.sha256 == expected_sha

        # 4. Access block (403) stops immediately without bypass
        dest4 = tmp_path / "blocked.json"
        r4 = stream_download_file("https://example.org/blocked.json", dest4, ccn="050025", client=client)
        assert r4.status == "blocked"
        assert r4.http_status == 403

        # 5. Manifest skips rows without URLs
        manifest = tmp_path / "manifest.csv"
        manifest.write_text(
            "\n".join(
                [
                    "ccn,hospital_name,state,city,mrf_url,mrf_format,schema_version,selection_bucket,selection_notes",
                    "050025,Hospital A,CA,San Diego,https://example.org/ok.json,json,cms_v3_2026_json,academic_teaching,test",
                    "450358,Hospital B,TX,Houston,,csv,cms_v2_wide_csv,academic_teaching,pending",
                ]
            ),
            encoding="utf-8",
        )
        batch = download_from_manifest(
            manifest,
            output_dir=tmp_path / "mrfs",
            receipt_path=tmp_path / "mrfs" / "receipts.json",
            client=client,
        )
        assert [b.status for b in batch] == ["downloaded", "skipped_no_url"]


def test_generate_selection_rationale_roundtrip(tmp_path: Path) -> None:
    """Verify rationale generator renders markdown from manifest."""
    out = tmp_path / "RATIONALE.md"
    generate_selection_rationale(DEFAULT_MANIFEST_PATH, out)
    text = out.read_text(encoding="utf-8")
    assert "California (`CA`)" in text
    assert "Texas (`TX`)" in text
    assert "academic_teaching" in text


def test_parse_official_cms_tab_files_with_banner(tmp_path: Path) -> None:
    """Verify FY2025 CMS Table 5 and Impact .txt banner + tab formats parse cleanly."""
    from src.acquisition.load_cms_reference import parse_ipps_table5

    t5 = tmp_path / "FY2025_Table5.txt"
    t5.write_text(
        '"TABLE 5. LIST OF MEDICARE SEVERITY DIAGNOSIS-RELATED GROUPS"\t\t\t\t\t\t\t\t\t\n'
        'MS-DRG \t"FY 2025 Correction Notice \nPost-Acute"\tSpecial Pay\tMDC\tTYPE\tMS-DRG Title\tWeights - Before Cap\tWeights - 10% Cap Applied \tGeometric mean LOS\tArithmetic mean LOS\n'
        '871\tYes\tNo\t18\tMED\tSEPTICEMIA OR SEVERE SEPSIS W/O MV >96 HOURS W MCC\t1.9542\t1.9542\t4.8\t6.3\n'
        '872\tYes\tNo\t18\tMED\tSEPTICEMIA OR SEVERE SEPSIS W/O MV >96 HOURS W/O MCC\t1.0715\t1.0715\t3.4\t4.2\n',
        encoding="utf-8",
    )
    rows = parse_ipps_table5(t5)
    assert len(rows) == 2
    assert rows[0]["ms_drg"] == "871"
    assert rows[0]["relative_weight"] == 1.9542
    assert rows[0]["severity_tier"] == "MCC"

    db_file = tmp_path / "cms_banner.duckdb"
    hinfo = tmp_path / "hinfo.csv"
    hinfo.write_text(
        "Facility ID,Facility Name,State,City/Town,Hospital Type,Hospital Ownership,Emergency Services,Hospital overall rating\n"
        "50112,UCLA SANTA MONICA MEDICAL CENTER,CA,Santa Monica,Acute Care Hospitals,Voluntary non-profit - Private,Yes,5\n",
        encoding="utf-8",
    )
    impact = tmp_path / "FY2025_Impact.txt"
    impact.write_text(
        "FY 2025 IPPS Impact File - Correction Notice\t\t\t\t\t\t\t\t\n"
        "Provider Number\tName\tGeographic Labor Market Area\tURGEO\tFY 2025 Wage Index\tResident to Bed Ratio\tBeds\tTCHOP\tDSHOPP\tOperating CCR\n"
        "50112\tUCLA SANTA MONICA\t31084\tLURBAN\t1.3672\t0.1450\t281\t0.089\t0.025\t0.214\n",
        encoding="utf-8",
    )
    load_hospital_general_info(hinfo, db_path=db_file, ccns={"050112"})
    updated = load_hcris_and_impact(impact, db_path=db_file)
    assert updated == 1
    with get_connection(db_file) as con:
        rec = con.execute(
            "SELECT cbsa, wage_index, ccr, teaching_status, bed_count FROM dim_hospitals WHERE ccn = '050112'"
        ).fetchone()
    assert rec is not None
    assert rec[0] == "31084"
    assert abs(rec[1] - 1.3672) < 1e-4
    assert abs(rec[2] - 0.214) < 1e-4
    assert rec[3] in ("Teaching", "Major Teaching")
    assert rec[4] == 281

"""Comprehensive API and pipeline tests for MediRate AI."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Ensure backend package is importable
BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

# Use an isolated temporary SQLite database for test runs
_tmp_dir = tempfile.TemporaryDirectory()
os.environ["MEDIRATE_DB_PATH"] = str(Path(_tmp_dir.name) / "test_medirate.db")

from app.main import app  # noqa: E402
from app.utils.config import SAMPLE_CSV_PATH, SAMPLE_JSON_PATH  # noqa: E402


@pytest.fixture(scope="module")
def client() -> TestClient:
    with TestClient(app) as c:
        yield c


def test_health_and_seeded_dashboard(client: TestClient) -> None:
    health = client.get("/api/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["llm_enabled"] is False
    assert body["active_dataset_id"] is not None

    dash = client.get("/api/dashboard")
    assert dash.status_code == 200
    d = dash.json()
    assert d["has_data"] is True
    assert d["kpis"]["hospital_count"] == 6
    assert d["kpis"]["procedure_count"] == 6
    assert d["kpis"]["payer_count"] == 3
    assert d["kpis"]["duplicate_count"] == 2
    assert d["kpis"]["excluded_count"] == 2
    assert d["kpis"]["potential_anomalies"] >= 5
    assert "not fraud" in d["notice"].lower()


def test_benchmarks_strict_comparability(client: TestClient) -> None:
    resp = client.get("/api/benchmark")
    assert resp.status_code == 200
    data = resp.json()
    groups = data["groups"]
    assert len(groups) > 0

    # EUR record and inpatient 99213 record must remain in separate groups from outpatient USD 99213
    eur_groups = [g for g in groups if g["procedure_code"] == "99213" and g["currency"] == "EUR"]
    assert len(eur_groups) == 1
    assert eur_groups[0]["record_count"] == 1
    assert eur_groups[0]["is_comparable"] is False

    inpat_99213 = [g for g in groups if g["procedure_code"] == "99213" and g["billing_class"] == "inpatient"]
    assert len(inpat_99213) == 1
    assert inpat_99213[0]["is_comparable"] is False

    # Filtered MRI group
    mri = client.get("/api/benchmark", params={"procedure_code": "70553", "payer_name": "BlueCross Demo"})
    assert mri.status_code == 200
    mri_data = mri.json()
    assert len(mri_data["groups"]) == 1
    grp = mri_data["groups"][0]
    assert grp["record_count"] == 6
    assert grp["iqr"] == round(grp["q3_rate"] - grp["q1_rate"], 2)


def test_anomalies_and_explainability(client: TestClient) -> None:
    resp = client.get("/api/anomalies", params={"anomalies_only": True})
    assert resp.status_code == 200
    data = resp.json()
    records = data["records"]
    assert len(records) >= 5

    # Deliberately high MRI anomaly (4450 vs ~1900 peer median) must be flagged
    mri_high = [r for r in records if r["procedure_code"] == "70553" and r["negotiated_rate"] == 4450.0]
    assert len(mri_high) == 1
    rec = mri_high[0]
    assert rec["iqr_flag"] is True
    assert rec["iqr_direction"] == "high"
    assert rec["deviation_pct"] > 100
    assert "not evidence of fraud" in rec["explanation"]["audit_notice"].lower()
    assert "fraud" not in rec["combined_status"].lower()

    # Low ECG anomaly (27.0 vs ~91.5 median) must also be caught by IQR
    ecg_low = [r for r in records if r["procedure_code"] == "93000" and r["negotiated_rate"] == 27.0]
    assert len(ecg_low) == 1
    assert ecg_low[0]["iqr_flag"] is True
    assert ecg_low[0]["iqr_direction"] == "low"

    # Insufficient peer records must NOT be flagged
    all_recs = client.get("/api/anomalies").json()["records"]
    eur_rec = [r for r in all_recs if r["currency"] == "EUR"]
    assert len(eur_rec) == 1
    assert eur_rec[0]["combined_status"] == "Insufficient Peers"
    assert eur_rec[0]["is_anomaly"] is False


def test_csv_report_export(client: TestClient) -> None:
    resp = client.get("/api/report", params={"anomalies_only": True})
    assert resp.status_code == 200
    assert "text/csv" in resp.headers["content-type"]
    text = resp.text
    header = text.splitlines()[0]
    assert "hospital_name" in header
    assert "negotiated_price" in header
    assert "benchmark_median" in header
    assert "deviation_pct" in header
    assert "explanation" in header
    assert "SYNTHETIC_DEMO" in text


def test_json_upload_with_aliases_and_full_pipeline(client: TestClient) -> None:
    json_bytes = SAMPLE_JSON_PATH.read_bytes()
    upload = client.post(
        "/api/upload",
        files={"file": ("alt_schema.json", json_bytes, "application/json")},
        data={"is_synthetic": "true"},
    )
    assert upload.status_code == 200
    up = upload.json()
    ds_id = up["dataset_id"]
    assert up["raw_row_count"] == 6
    assert up["missing_required_fields"] == []
    assert up["column_mapping"]["hospital_name"] == "provider_name"
    assert up["column_mapping"]["negotiated_rate"] == "negotiated_price"
    assert up["column_mapping"]["payer_name"] == "insurer"

    prep = client.post("/api/preprocess", json={"dataset_id": ds_id})
    assert prep.status_code == 200
    assert prep.json()["valid_row_count"] == 6

    det = client.post("/api/detect-anomalies", json={"dataset_id": ds_id})
    assert det.status_code == 200
    det_body = det.json()
    assert det_body["iqr_flagged_count"] == 1
    assert det_body["total_potential_anomalies"] >= 1


def test_invalid_upload_rejected(client: TestClient) -> None:
    bad_ext = client.post(
        "/api/upload",
        files={"file": ("notes.txt", b"hello world", "text/plain")},
    )
    assert bad_ext.status_code == 400

    empty_csv = client.post(
        "/api/upload",
        files={"file": ("empty.csv", b"", "text/csv")},
    )
    assert empty_csv.status_code == 400

    bad_json = client.post(
        "/api/upload",
        files={"file": ("broken.json", b"{not valid json", "application/json")},
    )
    assert bad_json.status_code == 400


def test_separate_contracts_not_silently_dropped(client: TestClient) -> None:
    csv_data = (
        "hospital_name,procedure_code,procedure_name,payer_name,negotiated_rate,billing_class,service_setting,currency,service_date\n"
        "Alpha Hosp,99213,Visit,Payer A,100,outpatient,clinic,USD,2026-01-01\n"
        "Alpha Hosp,99213,Visit,Payer A,120,outpatient,clinic,USD,2026-02-01\n"
        "Alpha Hosp,99213,Visit,Payer A,100,outpatient,clinic,USD,2026-01-01\n"
    ).encode("utf-8")
    up = client.post(
        "/api/upload",
        files={"file": ("contracts.csv", csv_data, "text/csv")},
    ).json()
    ds_id = up["dataset_id"]
    prep = client.post("/api/preprocess", json={"dataset_id": ds_id}).json()
    assert prep["valid_row_count"] == 2
    assert prep["duplicate_count"] == 1
    assert prep["excluded_count"] == 0


def test_trailing_currency_and_unanalyzed_report_error(client: TestClient) -> None:
    csv_data = (
        "hospital_name,procedure_code,payer_name,negotiated_rate,currency\n"
        "Alpha Hosp,70100,Payer A,150.00 USD,\n"
        "Beta Hosp,70100,Payer A,EUR 200.00,\n"
    ).encode("utf-8")
    up = client.post(
        "/api/upload",
        files={"file": ("currencies.csv", csv_data, "text/csv")},
    ).json()
    ds_id = up["dataset_id"]
    prep = client.post("/api/preprocess", json={"dataset_id": ds_id}).json()
    assert prep["valid_row_count"] == 2
    assert prep["currency_counts"]["USD"] == 1
    assert prep["currency_counts"]["EUR"] == 1

    rep = client.get("/api/report", params={"dataset_id": ds_id})
    assert rep.status_code == 400
    assert "anomaly detection" in rep.json()["detail"].lower()

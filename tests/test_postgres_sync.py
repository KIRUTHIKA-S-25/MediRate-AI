"""Tests for DuckDB-to-Postgres anonymized sync, DDL/indexes, and review preservation."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from src.acquisition.load_cms_reference import (
    load_hcris_and_impact,
    load_hospital_general_info,
    load_ipps_table5,
)
from src.anomalies.detector import detect_anomalies
from src.benchmarks.compute_benchmarks import populate_benchmarks
from src.db.sync_to_postgres import (
    POSTGRES_DDL_STATEMENTS,
    POSTGRES_INDEX_STATEMENTS,
    extract_anonymized_payload,
    sync_duckdb_to_postgres,
    sync_payload_to_postgres,
)
from src.normalization.normalize_rates import normalize_clean_rates
from src.quality.validator import audit_raw_mrf_drg


class _PgToSqliteCursor:
    """Lightweight DB-API cursor shim translating Postgres %s/DDL to SQLite for sync tests."""

    def __init__(self, inner: sqlite3.Cursor) -> None:
        self._inner = inner

    @staticmethod
    def _translate_sql(sql: str) -> str:
        s = sql.replace("%s", "?")
        s = s.replace("TIMESTAMPTZ NOT NULL DEFAULT NOW()", "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP")
        s = s.replace("DOUBLE PRECISION", "REAL")
        return s

    def execute(self, sql: str, params: Any = None) -> Any:
        t = self._translate_sql(sql)
        return self._inner.execute(t, params or ())

    def executemany(self, sql: str, seq: Any) -> Any:
        t = self._translate_sql(sql)
        return self._inner.executemany(t, seq)

    def fetchone(self) -> Any:
        return self._inner.fetchone()

    def fetchall(self) -> Any:
        return self._inner.fetchall()

    def close(self) -> None:
        self._inner.close()


class _PgToSqliteConn:
    def __init__(self) -> None:
        self._conn = sqlite3.connect(":memory:")

    def cursor(self) -> _PgToSqliteCursor:
        return _PgToSqliteCursor(self._conn.cursor())

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()


def test_postgres_ddl_and_required_indexes() -> None:
    """Verify Postgres DDL defines all 6 anonymized tables and required performance indexes."""
    ddl_all = "\n".join(POSTGRES_DDL_STATEMENTS)
    for tbl in (
        "hospitals_anon",
        "drg_catalog",
        "drg_benchmarks",
        "anomalies",
        "quality_scorecard",
        "auditor_reviews",
    ):
        assert f"CREATE TABLE IF NOT EXISTS {tbl}" in ddl_all
    assert "hospital_name" not in ddl_all
    assert "provider_ccn" not in ddl_all
    for status in ("unreviewed", "investigating", "false_positive", "confirmed_lead"):
        assert status in ddl_all

    idx_all = "\n".join(POSTGRES_INDEX_STATEMENTS)
    assert "(ms_drg, peer_group)" in idx_all
    assert "(hospital_anon_id, ms_drg)" in idx_all
    assert "(severity_score DESC)" in idx_all


def test_sync_extracts_anonymized_payload_and_preserves_auditor_reviews(tmp_path: Path) -> None:
    """Verify end-to-end extraction privacy, idempotent sync, and auditor_reviews preservation."""
    db_file = tmp_path / "pg_sync_src.duckdb"
    secrets = [
        ("050801", "Private Medical Center One"),
        ("050802", "Private Medical Center Two"),
        ("050803", "Private Medical Center Three"),
        ("050804", "Private Medical Center Four"),
    ]

    hosp_csv = tmp_path / "hosp.csv"
    hosp_csv.write_text(
        "\n".join(
            ["Facility ID,Facility Name,State,City/Town,Hospital Type,Hospital Ownership"]
            + [
                f"{ccn},{name},CA,Los Angeles,Acute Care Hospitals,Voluntary non-profit - Private"
                for ccn, name in secrets
            ]
        ),
        encoding="utf-8",
    )
    load_hospital_general_info(hosp_csv, db_path=db_file)

    hcris_csv = tmp_path / "hcris.csv"
    hcris_csv.write_text(
        "\n".join(
            ["Provider CCN,CBSA,Wage Index,CCR,Teaching Status,Urban Rural,Beds"]
            + [f"{ccn},31080,1.0,0.25,Major Teaching,urban,420" for ccn, _ in secrets]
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

    from src.db.schema import get_connection

    conn = get_connection(db_file)
    try:
        rows = [
            ("S1", "H_050801", "050801", secrets[0][1], 35000.0, "case rate", "negotiated_dollar"),
            ("S2", "H_050802", "050802", secrets[1][1], 7000.0, "per diem", "per_diem"),
            ("S3", "H_050803", "050803", secrets[2][1], 36000.0, "case rate", "negotiated_dollar"),
            ("S4", "H_050804", "050804", secrets[3][1], 115000.0, "case rate", "negotiated_dollar"),
        ]
        for rid, hid, ccn, hname, rate, meth, rtype in rows:
            conn.execute(
                """
                INSERT INTO raw_mrf_drg (
                    raw_id, hospital_id, source_file_name, schema_version,
                    hospital_name_raw, provider_ccn_raw, code_type_raw, code_raw,
                    description_raw, payer_name_raw, plan_name_raw, setting_raw,
                    methodology_raw, standard_charge_dollar_raw, gross_charge_raw,
                    discounted_cash_price_raw, median_allowed_amount_raw,
                    allowed_p10_raw, allowed_p90_raw, claim_count_raw, extra_attributes
                ) VALUES (?, ?, 'sync.json', 'cms_v3_2026_json', ?, ?, 'MS-DRG', '871',
                          'Sepsis', 'Aetna', 'PPO', 'inpatient', ?, ?, 100000.0, 25000.0,
                          35000.0, 28000.0, 42000.0, 15, ?)
                """,
                [rid, hid, hname, ccn, meth, rate, json.dumps({"rate_type": rtype})],
            )
    finally:
        conn.close()

    audit_raw_mrf_drg(db_path=db_file)
    normalize_clean_rates(db_path=db_file)
    populate_benchmarks(db_path=db_file, min_peer_group_size=3)
    detect_anomalies(db_path=db_file, contamination=0.25)

    payload = extract_anonymized_payload(db_file)
    assert len(payload.hospitals_anon) == 4
    assert len(payload.drg_catalog) == 1
    assert len(payload.drg_benchmarks) == 8  # 4 commercial + 4 cash
    assert len(payload.anomalies) >= 2
    assert len(payload.quality_scorecard) == 4

    # Check raw_rate recovery on per_diem row (7000/day * 5.1 GMLOS = 35700)
    per_diem_bm = next(r for r in payload.drg_benchmarks if r[8] == "PER_DIEM_X_GMLOS")
    assert per_diem_bm[7] == 35700.0
    assert per_diem_bm[9] == 7000.0
    assert per_diem_bm[10] == 5.1

    # Verify zero real hospital names or CCNs in extracted payload
    serialized = json.dumps(payload.model_dump(), default=str)
    for ccn, name in secrets:
        assert ccn not in serialized
        assert name not in serialized

    # Sync twice into SQLite-backed DB-API shim & verify auditor_reviews preservation
    pg_shim = _PgToSqliteConn()
    try:
        s1 = sync_payload_to_postgres(payload, pg_shim)
        assert s1.hospitals_anon == 4
        assert s1.anomalies == len(payload.anomalies)
        assert s1.auditor_reviews_seeded == len(payload.anomalies)

        # Simulate live auditor updating one anomaly review
        target_anom_id = payload.anomalies[0][0]
        cur = pg_shim.cursor()
        cur.execute(
            """
            UPDATE auditor_reviews
            SET review_status = 'confirmed_lead', auditor_note = 'Verified outlier'
            WHERE anomaly_id = %s
            """,
            (target_anom_id,),
        )
        pg_shim.commit()

        # Re-run sync (must be idempotent and MUST NOT wipe auditor_reviews)
        s2 = sync_payload_to_postgres(payload, pg_shim)
        assert s2.hospitals_anon == 4
        assert s2.anomalies == len(payload.anomalies)
        assert s2.auditor_reviews_preserved == len(payload.anomalies)
        assert s2.auditor_reviews_seeded == 0

        cur.execute(
            "SELECT review_status, auditor_note FROM auditor_reviews WHERE anomaly_id = %s",
            (target_anom_id,),
        )
        assert cur.fetchone() == ("confirmed_lead", "Verified outlier")
    finally:
        pg_shim.close()


def test_sync_requires_database_url(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Ensure sync_duckdb_to_postgres errors clearly if DATABASE_URL is unset."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValueError, match="DATABASE_URL"):
        sync_duckdb_to_postgres(db_path=tmp_path / "missing.duckdb")

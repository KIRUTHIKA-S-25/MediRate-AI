"""Tests for configuration, DuckDB schema DDL, and v_public_* privacy guarantees."""

from __future__ import annotations

from pathlib import Path
import duckdb

from config.settings import get_settings
from src.db.schema import (
    PUBLIC_VIEW_NAMES,
    TABLE_NAMES,
    get_connection,
    initialize_database,
)

FORBIDDEN_PUBLIC_COLUMNS = {
    "hospital_id",
    "hospital_name",
    "hospital_name_raw",
    "ccn",
    "provider_ccn",
    "provider_ccn_raw",
    "ein",
    "address",
    "city",
    "zip_code",
    "source_file_name",
    "source_url",
    "raw_payload",
}


def test_settings_and_directories() -> None:
    """Verify target DRGs, ghost-rate thresholds, and data directory configuration."""
    cfg = get_settings()
    assert {"871", "470", "291", "064"}.issubset(set(cfg.primary_target_drgs))
    assert cfg.ghost_thresholds.low_sentinel_max == 1.0
    assert cfg.ghost_thresholds.high_sentinel_min >= 999_999.0
    assert cfg.raw_mrfs_dir.is_dir()
    assert cfg.cms_reference_dir.is_dir()
    assert cfg.parquet_staging_dir.is_dir()


def test_schema_creates_all_tables_and_views(tmp_path: Path) -> None:
    """Verify initialize_database creates every required table and v_public_* view."""
    db_file = tmp_path / "test_medirate.duckdb"
    initialize_database(db_file)
    assert db_file.exists()

    conn = get_connection(db_file, read_only=True)
    try:
        rows = conn.execute(
            """
            SELECT table_name, table_type
            FROM information_schema.tables
            WHERE table_schema = 'main'
            """
        ).fetchall()
        objects = {name: kind for name, kind in rows}

        for table_name in TABLE_NAMES:
            assert table_name in objects
            assert objects[table_name] == "BASE TABLE"

        for view_name in PUBLIC_VIEW_NAMES:
            assert view_name in objects
            assert objects[view_name] == "VIEW"
            assert view_name.startswith("v_public_")
    finally:
        conn.close()


def test_required_table_columns(tmp_path: Path) -> None:
    """Verify key columns requested by the domain schema are present."""
    db_file = tmp_path / "columns_check.duckdb"
    initialize_database(db_file)

    expected_columns = {
        "dim_hospitals": {
            "hospital_anon_id",
            "state",
            "cbsa",
            "hospital_type",
            "ownership",
            "teaching_status",
            "bed_count",
            "wage_index",
            "ccr",
        },
        "dim_drg_reference": {
            "ms_drg",
            "mdc",
            "drg_type",
            "description",
            "relative_weight",
            "gmlos",
            "amlos",
            "severity_family",
            "severity_tier",
        },
        "dim_medicare_provider_drg": {
            "provider_ccn",
            "ms_drg",
            "discharges",
            "avg_covered_charges",
            "avg_total_payments",
            "avg_medicare_payments",
        },
        "raw_mrf_drg": {
            "source_file_name",
            "schema_version",
        },
        "mrf_quarantine": {
            "quarantine_reason",
            "raw_payload",
        },
        "fact_drg_rates_normalized": {
            "normalized_case_rate",
            "conversion_method",
            "sensitivity_low_rate",
            "sensitivity_high_rate",
            "median_allowed_amount",
            "allowed_p10",
            "allowed_p90",
            "claim_count",
        },
        "fact_drg_benchmarks": {
            "medicare_expected_payment",
            "pct_of_medicare",
            "wage_adjusted_peer_median",
            "wage_adjusted_peer_iqr",
            "wage_adjusted_peer_mad",
        },
        "fact_anomalies": {
            "anomaly_type",
            "severity_score",
            "explanation_text",
            "root_cause_hypothesis",
            "is_lead_disclaimer",
        },
    }

    conn = get_connection(db_file, read_only=True)
    try:
        for table_name, required_cols in expected_columns.items():
            cols = {
                row[0]
                for row in conn.execute(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema = 'main' AND table_name = ?
                    """,
                    [table_name],
                ).fetchall()
            }
            missing = required_cols - cols
            assert not missing, f"{table_name} missing columns: {missing}"
    finally:
        conn.close()


def test_public_views_never_expose_real_hospital_names_or_ccns(tmp_path: Path) -> None:
    """Ensure every v_public_* view exposes only hospital_anon_id and peer attributes."""
    db_file = tmp_path / "privacy_check.duckdb"
    initialize_database(db_file)

    secret_name = "Real Secret Memorial Hospital"
    secret_ccn = "050625"
    secret_ein = "95-1234567"
    secret_file = "real_secret_memorial_mrf.json"

    conn = duckdb.connect(str(db_file))
    try:
        conn.execute(
            """
            INSERT INTO dim_hospitals (
                hospital_id, ccn, ein, hospital_name, hospital_anon_id,
                address, city, zip_code, state, cbsa, cbsa_name,
                hospital_type, ownership, teaching_status, bed_count, wage_index, ccr
            ) VALUES (
                'H_INT_1', ?, ?, ?, 'HOSP_001',
                '123 Main St', 'Los Angeles', '90048', 'CA', '31080', 'Los Angeles-Long Beach-Anaheim',
                'Acute Care Hospitals', 'Voluntary non-profit - Private', 'Major Teaching', 886, 1.32, 0.24
            )
            """,
            [secret_ccn, secret_ein, secret_name],
        )
        conn.execute(
            """
            INSERT INTO dim_drg_reference (
                ms_drg, mdc, drg_type, description, relative_weight,
                gmlos, amlos, severity_family, severity_tier, severity_rank, fiscal_year, is_target_drg
            ) VALUES (
                '871', '18', 'MED', 'Septicemia or Severe Sepsis w/o MV >96 Hours w MCC',
                1.9309, 5.1, 6.5, '871-872', 'MCC', 3, 'FY2025', TRUE
            )
            """
        )
        conn.execute(
            """
            INSERT INTO dim_medicare_provider_drg (
                provider_ccn, ms_drg, fiscal_year, discharges,
                avg_covered_charges, avg_total_payments, avg_medicare_payments
            ) VALUES (?, '871', 'FY2024', 120, 95000.0, 21000.0, 18500.0)
            """,
            [secret_ccn],
        )
        conn.execute(
            """
            INSERT INTO raw_mrf_drg (
                raw_id, hospital_id, source_file_name, schema_version,
                hospital_name_raw, provider_ccn_raw, code_type_raw, code_raw
            ) VALUES ('RAW_1', 'H_INT_1', ?, 'cms_v3_2026_json', ?, ?, 'MS-DRG', '871')
            """,
            [secret_file, secret_name, secret_ccn],
        )
        conn.execute(
            """
            INSERT INTO mrf_quarantine (
                quarantine_id, raw_id, hospital_id, source_file_name,
                schema_version, code_raw, quarantine_reason, quarantine_category, raw_payload
            ) VALUES (
                'Q_1', 'RAW_1', 'H_INT_1', ?, 'cms_v3_2026_json',
                '871', 'ghost_rate_low', 'ghost_rate', '{"hospital_name": "Real Secret Memorial Hospital", "ccn": "050625"}'
            )
            """,
            [secret_file],
        )
        conn.execute(
            """
            INSERT INTO fact_drg_rates_normalized (
                rate_id, raw_id, hospital_id, ms_drg, payer_name,
                normalized_case_rate, conversion_method, sensitivity_low_rate, sensitivity_high_rate,
                median_allowed_amount, allowed_p10, allowed_p90, claim_count
            ) VALUES (
                'RATE_1', 'RAW_1', 'H_INT_1', '871', 'Aetna',
                42000.0, 'direct_case_rate', 42000.0, 42000.0,
                39000.0, 31000.0, 48000.0, 25
            )
            """
        )
        conn.execute(
            """
            INSERT INTO fact_drg_benchmarks (
                benchmark_id, rate_id, hospital_id, ms_drg, payer_name,
                peer_group_key, peer_group_size, normalized_case_rate,
                medicare_expected_payment, pct_of_medicare,
                wage_adjusted_peer_median, wage_adjusted_peer_iqr, wage_adjusted_peer_mad
            ) VALUES (
                'BM_1', 'RATE_1', 'H_INT_1', '871', 'Aetna',
                'CA|Major Teaching', 12, 42000.0,
                18500.0, 227.03,
                25000.0, 6000.0, 3100.0
            )
            """
        )
        conn.execute(
            """
            INSERT INTO fact_anomalies (
                anomaly_id, benchmark_id, rate_id, hospital_id, ms_drg, payer_name,
                anomaly_type, severity_score, explanation_text, root_cause_hypothesis, is_lead_disclaimer
            ) VALUES (
                'ANOM_1', 'BM_1', 'RATE_1', 'H_INT_1', '871', 'Aetna',
                'iqr_outlier', 82.5,
                'Rate exceeds peer upper IQR bound.',
                'Contracted carve-out or outlier stop-loss threshold.',
                TRUE
            )
            """
        )

        for view_name in PUBLIC_VIEW_NAMES:
            cols = {
                row[0]
                for row in conn.execute(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema = 'main' AND table_name = ?
                    """,
                    [view_name],
                ).fetchall()
            }
            assert "hospital_anon_id" in cols, f"{view_name} must expose hospital_anon_id"
            leaked_cols = cols & FORBIDDEN_PUBLIC_COLUMNS
            assert not leaked_cols, f"{view_name} exposes forbidden columns: {leaked_cols}"

            rows = conn.execute(f"SELECT * FROM {view_name}").fetchall()
            assert len(rows) == 1
            serialized = " ".join(str(cell) for row in rows for cell in row)
            assert "HOSP_001" in serialized
            assert secret_name not in serialized
            assert secret_ccn not in serialized
            assert secret_ein not in serialized
            assert secret_file not in serialized
    finally:
        conn.close()

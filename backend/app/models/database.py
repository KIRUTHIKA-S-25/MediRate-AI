"""SQLite database initialization and additive schema migration helpers for MediRate AI."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from app.utils.config import DB_PATH


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    target = Path(db_path or DB_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def db_session(db_path: Optional[Path] = None) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_columns(
    conn: sqlite3.Connection,
    table: str,
    columns: List[Tuple[str, str]],
) -> None:
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    for col_name, col_def in columns:
        if col_name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}")


def init_db(db_path: Optional[Path] = None) -> None:
    """Create all tables, run additive PS2 column migrations, and create indexes."""
    with db_session(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS datasets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                file_type TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'uploaded',
                is_synthetic INTEGER NOT NULL DEFAULT 0,
                uploaded_at TEXT NOT NULL,
                preprocessed_at TEXT,
                anomalies_detected_at TEXT,
                raw_row_count INTEGER NOT NULL DEFAULT 0,
                valid_row_count INTEGER NOT NULL DEFAULT 0,
                duplicate_count INTEGER NOT NULL DEFAULT 0,
                excluded_count INTEGER NOT NULL DEFAULT 0,
                column_mapping_json TEXT,
                source_columns_json TEXT,
                unmapped_columns_json TEXT,
                quality_summary_json TEXT,
                notes TEXT,
                schema_version TEXT DEFAULT 'generic'
            );

            CREATE TABLE IF NOT EXISTS raw_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dataset_id INTEGER NOT NULL,
                row_index INTEGER NOT NULL,
                raw_json TEXT NOT NULL,
                FOREIGN KEY (dataset_id) REFERENCES datasets(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS pricing_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dataset_id INTEGER NOT NULL,
                raw_record_id INTEGER,
                hospital_name TEXT,
                procedure_code TEXT,
                procedure_name TEXT,
                payer_name TEXT,
                negotiated_rate REAL,
                billing_class TEXT,
                service_setting TEXT,
                currency TEXT,
                service_date TEXT,
                is_valid INTEGER NOT NULL DEFAULT 1,
                is_duplicate INTEGER NOT NULL DEFAULT 0,
                exclusion_reason TEXT,
                group_key TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (dataset_id) REFERENCES datasets(id) ON DELETE CASCADE,
                FOREIGN KEY (raw_record_id) REFERENCES raw_records(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS benchmarks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dataset_id INTEGER NOT NULL,
                group_key TEXT NOT NULL,
                procedure_code TEXT NOT NULL,
                procedure_name TEXT NOT NULL,
                payer_name TEXT NOT NULL,
                billing_class TEXT NOT NULL,
                service_setting TEXT NOT NULL,
                currency TEXT NOT NULL,
                record_count INTEGER NOT NULL,
                median_rate REAL,
                q1_rate REAL,
                q3_rate REAL,
                iqr REAL,
                lower_bound REAL,
                upper_bound REAL,
                min_rate REAL,
                max_rate REAL,
                mean_rate REAL,
                is_comparable INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (dataset_id) REFERENCES datasets(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS anomaly_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dataset_id INTEGER NOT NULL,
                pricing_record_id INTEGER NOT NULL,
                group_key TEXT NOT NULL,
                hospital_name TEXT NOT NULL,
                procedure_code TEXT NOT NULL,
                procedure_name TEXT NOT NULL,
                payer_name TEXT NOT NULL,
                billing_class TEXT NOT NULL,
                service_setting TEXT NOT NULL,
                currency TEXT NOT NULL,
                service_date TEXT,
                negotiated_rate REAL NOT NULL,
                benchmark_median REAL,
                q1_rate REAL,
                q3_rate REAL,
                iqr REAL,
                lower_bound REAL,
                upper_bound REAL,
                deviation_pct REAL,
                iqr_flag INTEGER NOT NULL DEFAULT 0,
                iqr_direction TEXT,
                iso_flag INTEGER NOT NULL DEFAULT 0,
                iso_score REAL,
                combined_status TEXT NOT NULL,
                is_anomaly INTEGER NOT NULL DEFAULT 0,
                detection_algorithm TEXT NOT NULL,
                comparability_status TEXT NOT NULL,
                group_size INTEGER NOT NULL,
                explanation_json TEXT NOT NULL,
                explanation_text TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (dataset_id) REFERENCES datasets(id) ON DELETE CASCADE,
                FOREIGN KEY (pricing_record_id) REFERENCES pricing_records(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_raw_dataset ON raw_records(dataset_id);
            CREATE INDEX IF NOT EXISTS idx_pricing_dataset ON pricing_records(dataset_id);
            CREATE INDEX IF NOT EXISTS idx_pricing_group ON pricing_records(dataset_id, group_key);
            CREATE INDEX IF NOT EXISTS idx_benchmarks_dataset ON benchmarks(dataset_id);
            CREATE INDEX IF NOT EXISTS idx_anomalies_dataset ON anomaly_results(dataset_id);
            CREATE INDEX IF NOT EXISTS idx_anomalies_status ON anomaly_results(dataset_id, is_anomaly);

            -- Real CMS Reference Database Tables (replace static CSV mocks)
            CREATE TABLE IF NOT EXISTS cms_drg_weights (
                ms_drg TEXT PRIMARY KEY,
                drg_family TEXT,
                severity_level TEXT,
                severity_rank INTEGER DEFAULT 1,
                description TEXT NOT NULL,
                drg_weight REAL NOT NULL,
                gmlos REAL,
                amlos REAL,
                is_top_drg INTEGER NOT NULL DEFAULT 0,
                fiscal_year TEXT,
                data_source TEXT NOT NULL DEFAULT 'cms_ipps',
                is_reference_sample INTEGER NOT NULL DEFAULT 0,
                imported_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cms_hospital_info (
                ccn TEXT PRIMARY KEY,
                hospital_name TEXT NOT NULL,
                normalized_name TEXT NOT NULL,
                anon_id TEXT,
                state TEXT,
                region TEXT,
                city TEXT,
                zip_code TEXT,
                hospital_type TEXT,
                ownership TEXT,
                teaching_status TEXT,
                wage_index REAL,
                cost_to_charge_ratio REAL,
                cms_rating INTEGER,
                data_source TEXT NOT NULL DEFAULT 'cms_hospital_general',
                is_reference_sample INTEGER NOT NULL DEFAULT 0,
                imported_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cms_medicare_inpatient (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ccn TEXT NOT NULL,
                hospital_name TEXT NOT NULL,
                ms_drg TEXT NOT NULL,
                drg_description TEXT,
                state TEXT,
                city TEXT,
                total_discharges INTEGER,
                avg_covered_charges REAL,
                avg_total_payments REAL,
                avg_medicare_payments REAL,
                data_year TEXT,
                data_source TEXT NOT NULL DEFAULT 'cms_medicare_inpatient',
                imported_at TEXT NOT NULL,
                UNIQUE(ccn, ms_drg, data_year)
            );

            CREATE TABLE IF NOT EXISTS cms_sync_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                table_name TEXT NOT NULL,
                source_label TEXT NOT NULL,
                source_type TEXT NOT NULL,
                rows_imported INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL,
                message TEXT,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_cms_hosp_norm ON cms_hospital_info(normalized_name);
            CREATE INDEX IF NOT EXISTS idx_cms_hosp_state ON cms_hospital_info(state);
            CREATE INDEX IF NOT EXISTS idx_cms_inpat_drg ON cms_medicare_inpatient(ms_drg);
            CREATE INDEX IF NOT EXISTS idx_cms_inpat_ccn ON cms_medicare_inpatient(ccn);

            -- Auditor Disposition Change History (full audit trail)
            CREATE TABLE IF NOT EXISTS audit_disposition_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                anomaly_id INTEGER NOT NULL,
                dataset_id INTEGER NOT NULL,
                previous_status TEXT,
                new_status TEXT NOT NULL,
                reviewer_name TEXT,
                notes TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (anomaly_id) REFERENCES anomaly_results(id) ON DELETE CASCADE,
                FOREIGN KEY (dataset_id) REFERENCES datasets(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_disp_log_anomaly ON audit_disposition_log(anomaly_id);
            """
        )

        # Additive PS2 migrations (safe on existing SQLite DBs)
        _ensure_columns(
            conn,
            "datasets",
            [
                ("schema_version", "TEXT DEFAULT 'generic'"),
                ("data_source", "TEXT DEFAULT 'uploaded_mrf'"),
                ("ghost_rate_count", "INTEGER NOT NULL DEFAULT 0"),
                ("code_mixup_count", "INTEGER NOT NULL DEFAULT 0"),
                ("methodology_converted_count", "INTEGER NOT NULL DEFAULT 0"),
            ],
        )

        _ensure_columns(
            conn,
            "pricing_records",
            [
                ("code_type", "TEXT DEFAULT 'OTHER'"),
                ("drg_family", "TEXT"),
                ("severity_level", "TEXT"),
                ("severity_rank", "INTEGER"),
                ("methodology", "TEXT DEFAULT 'case_rate'"),
                ("raw_negotiated_value", "REAL"),
                ("normalization_formula", "TEXT"),
                ("normalization_assumed", "INTEGER NOT NULL DEFAULT 0"),
                ("gross_charge", "REAL"),
                ("discounted_cash_price", "REAL"),
                ("median_allowed_amount", "REAL"),
                ("allowed_p10", "REAL"),
                ("allowed_p90", "REAL"),
                ("claim_count", "INTEGER"),
                ("is_ghost_rate", "INTEGER NOT NULL DEFAULT 0"),
                ("ghost_rate_reason", "TEXT"),
                ("code_mixup_flag", "INTEGER NOT NULL DEFAULT 0"),
                ("hospital_anon_id", "TEXT"),
                ("hospital_state", "TEXT"),
                ("hospital_region", "TEXT"),
                ("hospital_type", "TEXT"),
                ("teaching_status", "TEXT"),
                ("wage_index", "REAL"),
                ("cost_to_charge_ratio", "REAL"),
                ("drg_weight", "REAL"),
                ("gmlos", "REAL"),
                ("medicare_expected_rate", "REAL"),
                ("pct_of_medicare", "REAL"),
                ("charge_to_allowed_ratio", "REAL"),
                ("peer_group_key", "TEXT"),
            ],
        )

        _ensure_columns(
            conn,
            "benchmarks",
            [
                ("code_type", "TEXT DEFAULT 'OTHER'"),
                ("medicare_expected_median", "REAL"),
                ("median_pct_of_medicare", "REAL"),
                ("peer_mode", "TEXT DEFAULT 'strict'"),
            ],
        )

        _ensure_columns(
            conn,
            "anomaly_results",
            [
                ("hospital_anon_id", "TEXT"),
                ("hospital_region", "TEXT"),
                ("hospital_type", "TEXT"),
                ("teaching_status", "TEXT"),
                ("code_type", "TEXT DEFAULT 'OTHER'"),
                ("drg_family", "TEXT"),
                ("severity_level", "TEXT"),
                ("methodology", "TEXT DEFAULT 'case_rate'"),
                ("normalization_formula", "TEXT"),
                ("raw_negotiated_value", "REAL"),
                ("gross_charge", "REAL"),
                ("discounted_cash_price", "REAL"),
                ("median_allowed_amount", "REAL"),
                ("allowed_p10", "REAL"),
                ("allowed_p90", "REAL"),
                ("claim_count", "INTEGER"),
                ("medicare_expected_rate", "REAL"),
                ("pct_of_medicare", "REAL"),
                ("charge_to_allowed_ratio", "REAL"),
                ("severity_inversion_flag", "INTEGER NOT NULL DEFAULT 0"),
                ("severity_inversion_note", "TEXT"),
                ("charge_inflation_flag", "INTEGER NOT NULL DEFAULT 0"),
                ("ghost_rate_flag", "INTEGER NOT NULL DEFAULT 0"),
                ("ghost_rate_reason", "TEXT"),
                ("code_mixup_flag", "INTEGER NOT NULL DEFAULT 0"),
                ("root_cause_hypothesis", "TEXT"),
                ("exposure_vs_median", "REAL NOT NULL DEFAULT 0"),
                ("exposure_vs_medicare", "REAL NOT NULL DEFAULT 0"),
                ("exposure_is_claim_weighted", "INTEGER NOT NULL DEFAULT 0"),
                ("priority_tier", "TEXT NOT NULL DEFAULT 'Info'"),
                ("priority_score", "REAL NOT NULL DEFAULT 0"),
                ("disposition_status", "TEXT NOT NULL DEFAULT 'Unreviewed'"),
                ("reviewer_name", "TEXT"),
                ("reviewer_notes", "TEXT"),
                ("reviewed_at", "TEXT"),
            ],
        )


def resolve_dataset_id(conn: sqlite3.Connection, dataset_id: Optional[int] = None) -> Optional[int]:
    """Return the requested dataset id or the most recently uploaded dataset id."""
    if dataset_id is not None:
        row = conn.execute("SELECT id FROM datasets WHERE id = ?", (dataset_id,)).fetchone()
        return int(row["id"]) if row else None
    row = conn.execute("SELECT id FROM datasets ORDER BY id DESC LIMIT 1").fetchone()
    return int(row["id"]) if row else None


def parse_json_field(val: Optional[str], fallback: Any) -> Any:
    if not val:
        return fallback
    try:
        return json.loads(val)
    except (json.JSONDecodeError, TypeError):
        return fallback

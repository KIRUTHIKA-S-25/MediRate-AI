"""DuckDB DDL schema and privacy-preserving public views for MediRate DRG analysis."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

import duckdb
import pyarrow as pa

from config.settings import get_settings

TABLE_NAMES: tuple[str, ...] = (
    "dim_hospitals",
    "dim_drg_reference",
    "dim_medicare_provider_drg",
    "raw_mrf_drg",
    "clean_mrf_drg",
    "mrf_quarantine",
    "fact_drg_rates_normalized",
    "fact_drg_benchmarks",
    "fact_anomalies",
)

PUBLIC_VIEW_NAMES: tuple[str, ...] = (
    "v_public_hospitals",
    "v_public_drg_rates",
    "v_public_drg_benchmarks",
    "v_public_anomalies",
    "v_public_medicare_peer_drg",
    "v_public_quarantine_summary",
    "v_public_ingestion_stats",
    "v_public_data_quality_scorecard",
)

DDL_STATEMENTS: tuple[str, ...] = (
    # 1. Hospital dimension: stores real metadata internally + hospital_anon_id
    """
    CREATE TABLE IF NOT EXISTS dim_hospitals (
        hospital_id VARCHAR PRIMARY KEY,
        ccn VARCHAR UNIQUE,
        ein VARCHAR,
        hospital_name VARCHAR NOT NULL,
        hospital_anon_id VARCHAR NOT NULL UNIQUE,
        address VARCHAR,
        city VARCHAR,
        zip_code VARCHAR,
        state VARCHAR(2),
        cbsa VARCHAR,
        cbsa_name VARCHAR,
        hospital_type VARCHAR,
        ownership VARCHAR,
        teaching_status VARCHAR,
        urban_rural VARCHAR,
        bed_count INTEGER,
        wage_index DOUBLE,
        ccr DOUBLE,
        ime_factor DOUBLE,
        dsh_factor DOUBLE,
        overall_rating INTEGER,
        emergency_services BOOLEAN,
        is_synthetic BOOLEAN NOT NULL DEFAULT FALSE,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """,
    # 2. MS-DRG IPPS reference dimension
    """
    CREATE TABLE IF NOT EXISTS dim_drg_reference (
        ms_drg VARCHAR PRIMARY KEY,
        mdc VARCHAR,
        drg_type VARCHAR,
        description VARCHAR NOT NULL,
        relative_weight DOUBLE,
        gmlos DOUBLE,
        amlos DOUBLE,
        severity_family VARCHAR,
        severity_tier VARCHAR,
        severity_rank INTEGER,
        fiscal_year VARCHAR,
        is_target_drg BOOLEAN NOT NULL DEFAULT FALSE,
        source_note VARCHAR
    );
    """,
    # 3. CMS Medicare Provider Inpatient DRG utilization & payment reference
    """
    CREATE TABLE IF NOT EXISTS dim_medicare_provider_drg (
        provider_ccn VARCHAR NOT NULL,
        ms_drg VARCHAR NOT NULL,
        fiscal_year VARCHAR NOT NULL DEFAULT 'FY2024',
        discharges INTEGER,
        avg_covered_charges DOUBLE,
        avg_total_payments DOUBLE,
        avg_medicare_payments DOUBLE,
        source_dataset VARCHAR,
        loaded_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (provider_ccn, ms_drg, fiscal_year)
    );
    """,
    # 4. Raw extracted MRF DRG rate rows + provenance metadata
    """
    CREATE TABLE IF NOT EXISTS raw_mrf_drg (
        raw_id VARCHAR PRIMARY KEY,
        hospital_id VARCHAR,
        source_file_name VARCHAR NOT NULL,
        source_file_hash VARCHAR,
        source_url VARCHAR,
        schema_version VARCHAR NOT NULL,
        hospital_name_raw VARCHAR,
        provider_ccn_raw VARCHAR,
        code_type_raw VARCHAR,
        code_raw VARCHAR,
        description_raw VARCHAR,
        payer_name_raw VARCHAR,
        plan_name_raw VARCHAR,
        billing_class_raw VARCHAR,
        setting_raw VARCHAR,
        methodology_raw VARCHAR,
        standard_charge_dollar_raw DOUBLE,
        standard_charge_percentage_raw DOUBLE,
        gross_charge_raw DOUBLE,
        discounted_cash_price_raw DOUBLE,
        estimated_amount_raw DOUBLE,
        median_allowed_amount_raw DOUBLE,
        allowed_p10_raw DOUBLE,
        allowed_p90_raw DOUBLE,
        claim_count_raw INTEGER,
        effective_date_raw VARCHAR,
        extra_attributes JSON,
        ingested_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """,
    # 5. Clean validated MRF DRG rows (pre-normalization)
    """
    CREATE TABLE IF NOT EXISTS clean_mrf_drg (
        clean_id VARCHAR PRIMARY KEY,
        raw_id VARCHAR NOT NULL,
        hospital_id VARCHAR,
        hospital_ccn VARCHAR,
        source_file_name VARCHAR NOT NULL,
        schema_version VARCHAR NOT NULL,
        ms_drg VARCHAR NOT NULL,
        code_type VARCHAR NOT NULL,
        description VARCHAR,
        payer_name VARCHAR,
        plan_name VARCHAR,
        billing_class VARCHAR,
        setting VARCHAR NOT NULL,
        rate_type VARCHAR NOT NULL,
        methodology_raw VARCHAR,
        standard_charge_dollar DOUBLE,
        standard_charge_percentage DOUBLE,
        gross_charge DOUBLE,
        discounted_cash_price DOUBLE,
        estimated_amount DOUBLE,
        median_allowed_amount DOUBLE,
        allowed_p10 DOUBLE,
        allowed_p90 DOUBLE,
        claim_count INTEGER,
        effective_date VARCHAR,
        validated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """,
    # 6. Quarantine table for rejected or suspect rows
    """
    CREATE TABLE IF NOT EXISTS mrf_quarantine (
        quarantine_id VARCHAR PRIMARY KEY,
        raw_id VARCHAR,
        hospital_id VARCHAR,
        source_file_name VARCHAR NOT NULL,
        schema_version VARCHAR,
        code_raw VARCHAR,
        quarantine_reason VARCHAR NOT NULL,
        quarantine_category VARCHAR,
        raw_payload JSON NOT NULL,
        quarantined_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """,
    # 6. Normalized $/case DRG rates + 2026 allowed-amount fields
    """
    CREATE TABLE IF NOT EXISTS fact_drg_rates_normalized (
        rate_id VARCHAR PRIMARY KEY,
        raw_id VARCHAR,
        hospital_id VARCHAR NOT NULL,
        ms_drg VARCHAR NOT NULL,
        payer_name VARCHAR NOT NULL,
        plan_name VARCHAR,
        billing_class VARCHAR,
        setting VARCHAR,
        original_methodology VARCHAR,
        normalized_case_rate DOUBLE NOT NULL,
        normalized_dollars_per_case DOUBLE,
        conversion_method VARCHAR NOT NULL,
        conversion_multiplier DOUBLE,
        conversion_formula VARCHAR,
        assumption_flag VARCHAR,
        assumption_note VARCHAR,
        sensitivity_low_rate DOUBLE,
        sensitivity_high_rate DOUBLE,
        gross_charge DOUBLE,
        discounted_cash_price DOUBLE,
        estimated_cost DOUBLE,
        median_allowed_amount DOUBLE,
        allowed_p10 DOUBLE,
        allowed_p90 DOUBLE,
        claim_count INTEGER,
        charge_to_allowed_ratio DOUBLE,
        is_ghost_suspect BOOLEAN NOT NULL DEFAULT FALSE,
        is_excluded_from_median BOOLEAN NOT NULL DEFAULT FALSE,
        normalized_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """,
    # 7. Medicare & wage-adjusted peer benchmarks
    """
    CREATE TABLE IF NOT EXISTS fact_drg_benchmarks (
        benchmark_id VARCHAR PRIMARY KEY,
        rate_id VARCHAR NOT NULL,
        hospital_id VARCHAR NOT NULL,
        ms_drg VARCHAR NOT NULL,
        payer_name VARCHAR NOT NULL,
        rate_category VARCHAR NOT NULL DEFAULT 'commercial',
        peer_group_key VARCHAR NOT NULL,
        peer_group_size INTEGER NOT NULL,
        normalized_case_rate DOUBLE NOT NULL,
        medicare_expected_payment DOUBLE,
        medicare_benchmark_source VARCHAR,
        pct_of_medicare DOUBLE,
        markup_over_cost DOUBLE,
        wage_adjusted_rate DOUBLE,
        peer_median_rate DOUBLE,
        peer_q1_rate DOUBLE,
        peer_q3_rate DOUBLE,
        peer_iqr DOUBLE,
        peer_mad DOUBLE,
        wage_adjusted_peer_median DOUBLE,
        wage_adjusted_peer_p25 DOUBLE,
        wage_adjusted_peer_p75 DOUBLE,
        wage_adjusted_peer_iqr DOUBLE,
        wage_adjusted_peer_mad DOUBLE,
        pct_medicare_peer_median DOUBLE,
        pct_medicare_peer_p25 DOUBLE,
        pct_medicare_peer_p75 DOUBLE,
        pct_medicare_peer_iqr DOUBLE,
        pct_medicare_peer_mad DOUBLE,
        overall_drg_median DOUBLE,
        overall_drg_p25 DOUBLE,
        overall_drg_p75 DOUBLE,
        overall_drg_iqr DOUBLE,
        overall_drg_mad DOUBLE,
        overall_pct_medicare_median DOUBLE,
        iqr_lower_bound DOUBLE,
        iqr_upper_bound DOUBLE,
        mad_z_score DOUBLE,
        peer_robust_z DOUBLE,
        deviation_vs_peer_pct DOUBLE,
        computed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """,
    # 8. Detected anomaly leads with explainability & mandatory lead disclaimer
    """
    CREATE TABLE IF NOT EXISTS fact_anomalies (
        anomaly_id VARCHAR PRIMARY KEY,
        benchmark_id VARCHAR,
        rate_id VARCHAR NOT NULL,
        hospital_id VARCHAR NOT NULL,
        ms_drg VARCHAR NOT NULL,
        payer_name VARCHAR,
        rate_category VARCHAR NOT NULL DEFAULT 'commercial',
        anomaly_type VARCHAR NOT NULL,
        detection_method VARCHAR,
        severity_tier VARCHAR,
        severity_score DOUBLE NOT NULL,
        ml_anomaly_score DOUBLE,
        confidence_boosted BOOLEAN NOT NULL DEFAULT FALSE,
        exposure_vs_peer_median DOUBLE,
        exposure_vs_medicare DOUBLE,
        explanation_text VARCHAR NOT NULL,
        root_cause_hypothesis VARCHAR NOT NULL,
        is_lead_disclaimer BOOLEAN NOT NULL DEFAULT TRUE,
        lead_disclaimer_text VARCHAR NOT NULL DEFAULT 'Investigation lead only — rate variation does not establish overpayment.',
        reviewer_disposition VARCHAR NOT NULL DEFAULT 'Unreviewed',
        reviewer_notes VARCHAR,
        detected_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """,
)

PUBLIC_VIEW_STATEMENTS: tuple[str, ...] = (
    # Public hospital peer view: NEVER exposes hospital_id, hospital_name, ccn, ein, address, city, zip_code
    """
    CREATE OR REPLACE VIEW v_public_hospitals AS
    SELECT
        hospital_anon_id,
        state,
        cbsa,
        cbsa_name,
        hospital_type,
        ownership,
        teaching_status,
        bed_count,
        wage_index,
        ccr,
        overall_rating,
        emergency_services,
        is_synthetic
    FROM dim_hospitals;
    """,
    # Public normalized DRG rates view
    """
    CREATE OR REPLACE VIEW v_public_drg_rates AS
    SELECT
        f.rate_id,
        h.hospital_anon_id,
        h.state,
        h.cbsa,
        h.cbsa_name,
        h.hospital_type,
        h.ownership,
        h.teaching_status,
        h.bed_count,
        h.wage_index,
        h.ccr,
        f.ms_drg,
        d.mdc,
        d.drg_type,
        d.description AS drg_description,
        d.relative_weight,
        d.gmlos,
        d.amlos,
        d.severity_family,
        d.severity_tier,
        f.payer_name,
        f.plan_name,
        f.billing_class,
        f.setting,
        f.original_methodology,
        f.normalized_case_rate,
        COALESCE(f.normalized_dollars_per_case, f.normalized_case_rate) AS normalized_dollars_per_case,
        f.conversion_method,
        f.conversion_multiplier,
        f.conversion_formula,
        f.assumption_flag,
        f.assumption_note,
        f.sensitivity_low_rate,
        f.sensitivity_high_rate,
        f.gross_charge,
        f.discounted_cash_price,
        f.discounted_cash_price AS cash_price,
        f.estimated_cost,
        f.median_allowed_amount,
        f.allowed_p10,
        f.allowed_p90,
        f.claim_count,
        f.charge_to_allowed_ratio,
        f.is_ghost_suspect,
        f.is_excluded_from_median,
        f.normalized_at
    FROM fact_drg_rates_normalized f
    INNER JOIN dim_hospitals h ON f.hospital_id = h.hospital_id
    LEFT JOIN dim_drg_reference d ON f.ms_drg = d.ms_drg;
    """,
    # Public DRG benchmarks view
    """
    CREATE OR REPLACE VIEW v_public_drg_benchmarks AS
    SELECT
        b.benchmark_id,
        b.rate_id,
        h.hospital_anon_id,
        h.state,
        h.cbsa,
        h.cbsa_name,
        h.hospital_type,
        h.ownership,
        h.teaching_status,
        h.bed_count,
        h.wage_index,
        h.ccr,
        b.ms_drg,
        d.mdc,
        d.drg_type,
        d.description AS drg_description,
        d.relative_weight,
        d.gmlos,
        d.severity_family,
        d.severity_tier,
        b.payer_name,
        b.rate_category,
        b.peer_group_key,
        b.peer_group_size,
        b.normalized_case_rate,
        b.normalized_case_rate AS normalized_dollars_per_case,
        b.medicare_expected_payment,
        b.medicare_benchmark_source,
        b.pct_of_medicare,
        b.markup_over_cost,
        b.wage_adjusted_rate,
        b.wage_adjusted_rate AS wage_adj_dollars,
        b.peer_median_rate,
        b.peer_q1_rate,
        b.peer_q3_rate,
        b.peer_iqr,
        b.peer_mad,
        b.wage_adjusted_peer_median,
        b.wage_adjusted_peer_p25,
        b.wage_adjusted_peer_p75,
        b.wage_adjusted_peer_iqr,
        b.wage_adjusted_peer_mad,
        b.pct_medicare_peer_median,
        b.pct_medicare_peer_p25,
        b.pct_medicare_peer_p75,
        b.pct_medicare_peer_iqr,
        b.pct_medicare_peer_mad,
        b.overall_drg_median,
        b.overall_drg_p25,
        b.overall_drg_p75,
        b.overall_drg_iqr,
        b.overall_drg_mad,
        b.overall_pct_medicare_median,
        b.iqr_lower_bound,
        b.iqr_upper_bound,
        b.mad_z_score,
        b.peer_robust_z,
        b.deviation_vs_peer_pct,
        b.computed_at
    FROM fact_drg_benchmarks b
    INNER JOIN dim_hospitals h ON b.hospital_id = h.hospital_id
    LEFT JOIN dim_drg_reference d ON b.ms_drg = d.ms_drg;
    """,
    # Public anomaly leads view
    """
    CREATE OR REPLACE VIEW v_public_anomalies AS
    SELECT
        a.anomaly_id,
        a.benchmark_id,
        a.rate_id,
        h.hospital_anon_id,
        h.state,
        h.cbsa,
        h.cbsa_name,
        h.hospital_type,
        h.ownership,
        h.teaching_status,
        h.bed_count,
        h.wage_index,
        h.ccr,
        a.ms_drg,
        d.mdc,
        d.drg_type,
        d.description AS drg_description,
        d.severity_family,
        d.severity_tier AS drg_severity_tier,
        a.payer_name,
        a.rate_category,
        a.anomaly_type,
        a.detection_method,
        a.severity_tier,
        a.severity_score,
        a.ml_anomaly_score,
        a.confidence_boosted,
        a.exposure_vs_peer_median,
        a.exposure_vs_medicare,
        a.explanation_text,
        a.root_cause_hypothesis,
        a.is_lead_disclaimer,
        a.lead_disclaimer_text,
        a.lead_disclaimer_text AS disclaimer,
        a.reviewer_disposition,
        a.detected_at
    FROM fact_anomalies a
    INNER JOIN dim_hospitals h ON a.hospital_id = h.hospital_id
    LEFT JOIN dim_drg_reference d ON a.ms_drg = d.ms_drg;
    """,
    # Public Medicare peer DRG reference view (replaces provider_ccn with hospital_anon_id)
    """
    CREATE OR REPLACE VIEW v_public_medicare_peer_drg AS
    SELECT
        h.hospital_anon_id,
        h.state,
        h.cbsa,
        h.cbsa_name,
        h.hospital_type,
        h.ownership,
        h.teaching_status,
        h.bed_count,
        h.wage_index,
        m.ms_drg,
        d.mdc,
        d.drg_type,
        d.description AS drg_description,
        d.relative_weight,
        m.fiscal_year,
        m.discharges,
        m.avg_covered_charges,
        m.avg_total_payments,
        m.avg_medicare_payments
    FROM dim_medicare_provider_drg m
    INNER JOIN dim_hospitals h ON m.provider_ccn = h.ccn
    LEFT JOIN dim_drg_reference d ON m.ms_drg = d.ms_drg;
    """,
    # Public quarantine summary view (never exposes raw_payload, source_file_name, real name, or CCN)
    """
    CREATE OR REPLACE VIEW v_public_quarantine_summary AS
    SELECT
        q.quarantine_id,
        COALESCE(h.hospital_anon_id, 'UNMATCHED') AS hospital_anon_id,
        h.state,
        h.hospital_type,
        h.teaching_status,
        q.schema_version,
        q.code_raw,
        q.quarantine_reason,
        q.quarantine_category,
        q.quarantined_at
    FROM mrf_quarantine q
    LEFT JOIN dim_hospitals h ON q.hospital_id = h.hospital_id;
    """,
    # Public ingestion stats view (aggregates by hospital_anon_id and schema_version; never exposes source_file_name)
    """
    CREATE OR REPLACE VIEW v_public_ingestion_stats AS
    SELECT
        COALESCE(h.hospital_anon_id, 'UNMATCHED') AS hospital_anon_id,
        h.state,
        h.hospital_type,
        h.teaching_status,
        r.schema_version,
        COUNT(*) AS raw_drg_rows,
        COUNT(DISTINCT r.code_raw) AS distinct_codes_raw,
        COUNT(DISTINCT r.payer_name_raw) AS distinct_payers_raw,
        MAX(r.ingested_at) AS last_ingested_at
    FROM raw_mrf_drg r
    LEFT JOIN dim_hospitals h ON r.hospital_id = h.hospital_id
    GROUP BY
        COALESCE(h.hospital_anon_id, 'UNMATCHED'),
        h.state,
        h.hospital_type,
        h.teaching_status,
        r.schema_version;
    """,
)

QUALITY_VIEW_STATEMENTS: tuple[str, ...] = (
    # Per-hospital data quality scorecard (privacy-safe: uses hospital_anon_id only)
    """
    CREATE OR REPLACE VIEW v_data_quality_scorecard AS
    WITH raw_agg AS (
        SELECT
            COALESCE(r.hospital_id, 'UNMATCHED') AS hospital_key,
            MAX(r.hospital_id) AS hospital_id,
            COUNT(*) AS total_drg_rows,
            SUM(
                CASE
                    WHEN r.median_allowed_amount_raw IS NOT NULL
                      OR r.allowed_p10_raw IS NOT NULL
                      OR r.allowed_p90_raw IS NOT NULL
                    THEN 1 ELSE 0
                END
            ) AS rows_with_2026_allowed
        FROM raw_mrf_drg r
        GROUP BY COALESCE(r.hospital_id, 'UNMATCHED')
    ),
    clean_agg AS (
        SELECT
            COALESCE(c.hospital_id, 'UNMATCHED') AS hospital_key,
            COUNT(*) AS valid_rows
        FROM clean_mrf_drg c
        GROUP BY COALESCE(c.hospital_id, 'UNMATCHED')
    ),
    quar_agg AS (
        SELECT
            COALESCE(q.hospital_id, 'UNMATCHED') AS hospital_key,
            COUNT(*) AS quarantined_rows,
            SUM(CASE WHEN q.quarantine_category = 'ghost_rate' THEN 1 ELSE 0 END) AS ghost_rate_rows,
            SUM(CASE WHEN q.quarantine_category = 'apr_drg_mixup' THEN 1 ELSE 0 END) AS apr_drg_mixup_rows,
            SUM(CASE WHEN q.quarantine_category = 'missing_fields' THEN 1 ELSE 0 END) AS missing_field_rows,
            SUM(CASE WHEN q.quarantine_category = 'paid_data_integrity' THEN 1 ELSE 0 END) AS paid_integrity_rows
        FROM mrf_quarantine q
        GROUP BY COALESCE(q.hospital_id, 'UNMATCHED')
    )
    SELECT
        COALESCE(h.hospital_anon_id, 'UNMATCHED') AS hospital_anon_id,
        h.state,
        h.hospital_type,
        h.ownership,
        h.teaching_status,
        ra.total_drg_rows,
        COALESCE(ca.valid_rows, 0) AS valid_rows,
        COALESCE(qa.quarantined_rows, 0) AS quarantined_rows,
        COALESCE(qa.ghost_rate_rows, 0) AS ghost_rate_rows,
        COALESCE(qa.apr_drg_mixup_rows, 0) AS apr_drg_mixup_rows,
        COALESCE(qa.missing_field_rows, 0) AS missing_field_rows,
        COALESCE(qa.paid_integrity_rows, 0) AS paid_integrity_rows,
        ra.rows_with_2026_allowed,
        ROUND(100.0 * COALESCE(ca.valid_rows, 0) / NULLIF(ra.total_drg_rows, 0), 2) AS pct_valid,
        ROUND(100.0 * COALESCE(qa.ghost_rate_rows, 0) / NULLIF(ra.total_drg_rows, 0), 2) AS pct_ghost_rates,
        ROUND(100.0 * COALESCE(qa.apr_drg_mixup_rows, 0) / NULLIF(ra.total_drg_rows, 0), 2) AS pct_apr_drg_mixups,
        ROUND(100.0 * COALESCE(qa.missing_field_rows, 0) / NULLIF(ra.total_drg_rows, 0), 2) AS pct_missing_fields,
        ROUND(100.0 * COALESCE(qa.paid_integrity_rows, 0) / NULLIF(ra.total_drg_rows, 0), 2) AS pct_paid_integrity_errors,
        ROUND(100.0 * ra.rows_with_2026_allowed / NULLIF(ra.total_drg_rows, 0), 2) AS pct_with_2026_allowed
    FROM raw_agg ra
    LEFT JOIN clean_agg ca ON ra.hospital_key = ca.hospital_key
    LEFT JOIN quar_agg qa ON ra.hospital_key = qa.hospital_key
    LEFT JOIN dim_hospitals h ON ra.hospital_id = h.hospital_id;
    """,
    """
    CREATE OR REPLACE VIEW v_public_data_quality_scorecard AS
    SELECT * FROM v_data_quality_scorecard;
    """,
)


def get_connection(db_path: Path | str | None = None, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    """Open a DuckDB connection for the configured or specified database path."""
    target_path = Path(db_path) if db_path is not None else get_settings().duckdb_path
    target_path.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(target_path), read_only=read_only)


MIGRATION_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE dim_hospitals ADD COLUMN IF NOT EXISTS overall_rating INTEGER;",
    "ALTER TABLE dim_hospitals ADD COLUMN IF NOT EXISTS emergency_services BOOLEAN;",
    "ALTER TABLE dim_hospitals ADD COLUMN IF NOT EXISTS urban_rural VARCHAR;",
    "ALTER TABLE dim_hospitals ADD COLUMN IF NOT EXISTS ime_factor DOUBLE;",
    "ALTER TABLE dim_hospitals ADD COLUMN IF NOT EXISTS dsh_factor DOUBLE;",
    "ALTER TABLE fact_drg_rates_normalized ADD COLUMN IF NOT EXISTS normalized_dollars_per_case DOUBLE;",
    "ALTER TABLE fact_drg_rates_normalized ADD COLUMN IF NOT EXISTS conversion_multiplier DOUBLE;",
    "ALTER TABLE fact_drg_rates_normalized ADD COLUMN IF NOT EXISTS assumption_note VARCHAR;",
    "ALTER TABLE fact_drg_rates_normalized ADD COLUMN IF NOT EXISTS estimated_cost DOUBLE;",
    "ALTER TABLE fact_drg_benchmarks ADD COLUMN IF NOT EXISTS rate_category VARCHAR DEFAULT 'commercial';",
    "ALTER TABLE fact_drg_benchmarks ADD COLUMN IF NOT EXISTS markup_over_cost DOUBLE;",
    "ALTER TABLE fact_drg_benchmarks ADD COLUMN IF NOT EXISTS wage_adjusted_peer_p25 DOUBLE;",
    "ALTER TABLE fact_drg_benchmarks ADD COLUMN IF NOT EXISTS wage_adjusted_peer_p75 DOUBLE;",
    "ALTER TABLE fact_drg_benchmarks ADD COLUMN IF NOT EXISTS pct_medicare_peer_median DOUBLE;",
    "ALTER TABLE fact_drg_benchmarks ADD COLUMN IF NOT EXISTS pct_medicare_peer_p25 DOUBLE;",
    "ALTER TABLE fact_drg_benchmarks ADD COLUMN IF NOT EXISTS pct_medicare_peer_p75 DOUBLE;",
    "ALTER TABLE fact_drg_benchmarks ADD COLUMN IF NOT EXISTS pct_medicare_peer_iqr DOUBLE;",
    "ALTER TABLE fact_drg_benchmarks ADD COLUMN IF NOT EXISTS pct_medicare_peer_mad DOUBLE;",
    "ALTER TABLE fact_drg_benchmarks ADD COLUMN IF NOT EXISTS overall_drg_median DOUBLE;",
    "ALTER TABLE fact_drg_benchmarks ADD COLUMN IF NOT EXISTS overall_drg_p25 DOUBLE;",
    "ALTER TABLE fact_drg_benchmarks ADD COLUMN IF NOT EXISTS overall_drg_p75 DOUBLE;",
    "ALTER TABLE fact_drg_benchmarks ADD COLUMN IF NOT EXISTS overall_drg_iqr DOUBLE;",
    "ALTER TABLE fact_drg_benchmarks ADD COLUMN IF NOT EXISTS overall_drg_mad DOUBLE;",
    "ALTER TABLE fact_drg_benchmarks ADD COLUMN IF NOT EXISTS overall_pct_medicare_median DOUBLE;",
    "ALTER TABLE fact_drg_benchmarks ADD COLUMN IF NOT EXISTS peer_robust_z DOUBLE;",
    "ALTER TABLE fact_anomalies ADD COLUMN IF NOT EXISTS rate_category VARCHAR DEFAULT 'commercial';",
    "ALTER TABLE fact_anomalies ADD COLUMN IF NOT EXISTS ml_anomaly_score DOUBLE;",
    "ALTER TABLE fact_anomalies ADD COLUMN IF NOT EXISTS confidence_boosted BOOLEAN DEFAULT FALSE;",
)


def bulk_insert_tuples(
    conn: duckdb.DuckDBPyConnection,
    table_name: str,
    columns: Sequence[str],
    rows: Sequence[tuple[Any, ...]],
    *,
    or_replace: bool = False,
) -> int:
    """Bulk-insert row tuples into DuckDB via Arrow (~100x faster than executemany)."""
    if not rows:
        return 0
    arrays = [pa.array([row[idx] for row in rows]) for idx in range(len(columns))]
    arrow_tbl = pa.Table.from_arrays(arrays, names=list(columns))
    temp_name = "_medirate_bulk_tmp"
    col_list = ", ".join(columns)
    verb = "INSERT OR REPLACE INTO" if or_replace else "INSERT INTO"
    conn.register(temp_name, arrow_tbl)
    try:
        conn.execute(f"{verb} {table_name} ({col_list}) SELECT {col_list} FROM {temp_name}")
    finally:
        conn.unregister(temp_name)
    return len(rows)


def initialize_database(db_path: Path | str | None = None) -> Path:
    """Create all tables and privacy-preserving public views in DuckDB."""
    target_path = Path(db_path) if db_path is not None else get_settings().duckdb_path
    conn = get_connection(target_path)
    try:
        for ddl in DDL_STATEMENTS:
            conn.execute(ddl)
        for migration in MIGRATION_STATEMENTS:
            conn.execute(migration)
        for view_ddl in PUBLIC_VIEW_STATEMENTS:
            conn.execute(view_ddl)
        for qview_ddl in QUALITY_VIEW_STATEMENTS:
            conn.execute(qview_ddl)
    finally:
        conn.close()
    return target_path


if __name__ == "__main__":
    initialized_path = initialize_database()
    print(f"Initialized DuckDB schema at {initialized_path}")

"""Idempotent sync pipeline pushing anonymized DuckDB outputs into Cloud Postgres (Neon / Supabase)."""

from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from config.settings import get_settings
from src.db.schema import get_connection, initialize_database

logger = logging.getLogger(__name__)

POSTGRES_DDL_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS hospitals_anon (
        hospital_anon_id VARCHAR(32) PRIMARY KEY,
        state VARCHAR(2),
        hospital_type VARCHAR(128),
        ownership VARCHAR(128),
        teaching_status VARCHAR(64),
        bed_tier VARCHAR(32),
        wage_index DOUBLE PRECISION,
        ccr DOUBLE PRECISION,
        peer_group VARCHAR(256)
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS drg_catalog (
        ms_drg VARCHAR(8) PRIMARY KEY,
        description TEXT NOT NULL,
        mdc VARCHAR(16),
        relative_weight DOUBLE PRECISION,
        gmlos DOUBLE PRECISION,
        amlos DOUBLE PRECISION,
        severity_family VARCHAR(32),
        severity_tier VARCHAR(32),
        is_top_drg BOOLEAN NOT NULL DEFAULT FALSE
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS drg_benchmarks (
        benchmark_id VARCHAR(128) PRIMARY KEY,
        hospital_anon_id VARCHAR(32) NOT NULL,
        ms_drg VARCHAR(8) NOT NULL,
        payer_name VARCHAR(128) NOT NULL,
        plan_name VARCHAR(128),
        rate_category VARCHAR(32) NOT NULL DEFAULT 'commercial',
        peer_group VARCHAR(256) NOT NULL,
        normalized_dollars_per_case DOUBLE PRECISION NOT NULL,
        conversion_method VARCHAR(64),
        raw_rate DOUBLE PRECISION,
        conversion_multiplier DOUBLE PRECISION,
        gross_charge DOUBLE PRECISION,
        cash_price DOUBLE PRECISION,
        estimated_cost DOUBLE PRECISION,
        medicare_benchmark DOUBLE PRECISION,
        pct_of_medicare DOUBLE PRECISION,
        wage_adj_dollars DOUBLE PRECISION,
        peer_median DOUBLE PRECISION,
        peer_mad DOUBLE PRECISION,
        peer_robust_z DOUBLE PRECISION,
        median_allowed_2026 DOUBLE PRECISION,
        p10_allowed_2026 DOUBLE PRECISION,
        p90_allowed_2026 DOUBLE PRECISION,
        claim_count_2026 INTEGER
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS anomalies (
        id VARCHAR(128) PRIMARY KEY,
        hospital_anon_id VARCHAR(32) NOT NULL,
        ms_drg VARCHAR(8) NOT NULL,
        peer_group VARCHAR(256),
        payer_name VARCHAR(128),
        plan_name VARCHAR(128),
        anomaly_type VARCHAR(64) NOT NULL,
        severity_score DOUBLE PRECISION NOT NULL,
        ml_anomaly_score DOUBLE PRECISION,
        sensitivity_stability_score DOUBLE PRECISION,
        explanation_text TEXT NOT NULL,
        root_cause_hypothesis TEXT NOT NULL,
        math_trace_json TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS quality_scorecard (
        hospital_anon_id VARCHAR(32) PRIMARY KEY,
        state VARCHAR(2),
        hospital_type VARCHAR(128),
        schema_formats TEXT,
        total_drg_rows INTEGER NOT NULL DEFAULT 0,
        valid_rows INTEGER NOT NULL DEFAULT 0,
        quarantined_rows INTEGER NOT NULL DEFAULT 0,
        pct_valid DOUBLE PRECISION,
        ghost_rate_pct DOUBLE PRECISION,
        apr_drg_mixup_pct DOUBLE PRECISION,
        missing_field_pct DOUBLE PRECISION,
        paid_integrity_error_pct DOUBLE PRECISION,
        pct_with_2026_allowed DOUBLE PRECISION,
        conversion_method_mix_json TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS auditor_reviews (
        anomaly_id VARCHAR(128) PRIMARY KEY,
        review_status VARCHAR(32) NOT NULL DEFAULT 'unreviewed'
            CHECK (review_status IN ('unreviewed', 'investigating', 'false_positive', 'confirmed_lead')),
        auditor_note TEXT,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
    );
    """,
)

POSTGRES_INDEX_STATEMENTS: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS idx_hospitals_anon_peer_group ON hospitals_anon (peer_group);",
    "CREATE INDEX IF NOT EXISTS idx_drg_benchmarks_drg_peer_group ON drg_benchmarks (ms_drg, peer_group);",
    "CREATE INDEX IF NOT EXISTS idx_drg_benchmarks_hosp_drg ON drg_benchmarks (hospital_anon_id, ms_drg);",
    "CREATE INDEX IF NOT EXISTS idx_anomalies_drg_peer_group ON anomalies (ms_drg, peer_group);",
    "CREATE INDEX IF NOT EXISTS idx_anomalies_hosp_drg ON anomalies (hospital_anon_id, ms_drg);",
    "CREATE INDEX IF NOT EXISTS idx_anomalies_severity_desc ON anomalies (severity_score DESC);",
)


class PostgresSyncPayload(BaseModel):
    """Anonymized table rows extracted from DuckDB ready for Postgres upload."""

    hospitals_anon: list[tuple[Any, ...]] = Field(default_factory=list)
    drg_catalog: list[tuple[Any, ...]] = Field(default_factory=list)
    drg_benchmarks: list[tuple[Any, ...]] = Field(default_factory=list)
    anomalies: list[tuple[Any, ...]] = Field(default_factory=list)
    quality_scorecard: list[tuple[Any, ...]] = Field(default_factory=list)


class PostgresSyncSummary(BaseModel):
    """Transferred row counts per table after idempotent Postgres sync."""

    hospitals_anon: int = 0
    drg_catalog: int = 0
    drg_benchmarks: int = 0
    anomalies: int = 0
    quality_scorecard: int = 0
    auditor_reviews_seeded: int = 0
    auditor_reviews_preserved: int = 0


def _compute_bed_tier(bed_count: int | None) -> str:
    if bed_count is None or bed_count <= 0:
        return "unknown_beds"
    if bed_count >= 300:
        return "large_300plus"
    if bed_count >= 100:
        return "medium_100_299"
    return "small_lt100"


def _compute_sensitivity_stability(
    rate: float | None,
    low_rate: float | None,
    high_rate: float | None,
    peer_median: float | None,
) -> float | None:
    """Return [0, 1] stability score reflecting sensitivity band width & directional consistency vs peer median."""
    if rate is None or rate <= 0:
        return None
    if low_rate is None or high_rate is None:
        return 1.0
    if low_rate == high_rate:
        return 1.0

    spread_ratio = abs(high_rate - low_rate) / max(rate, 1.0)
    base_stability = max(0.0, 1.0 - min(1.0, spread_ratio / 2.0))
    if peer_median is not None and peer_median > 0:
        same_side = (low_rate >= peer_median and rate >= peer_median) or (
            high_rate <= peer_median and rate <= peer_median
        )
        if not same_side:
            base_stability *= 0.75
    return round(base_stability, 4)


def extract_anonymized_payload(db_path: Path | str | None = None) -> PostgresSyncPayload:
    """Read ONLY anonymized v_public_* views and dim_drg_reference from DuckDB."""
    initialize_database(db_path)
    conn = get_connection(db_path, read_only=True)
    payload = PostgresSyncPayload()
    try:
        # 1. hospitals_anon (from v_public_hospitals + peer_group from v_public_drg_benchmarks)
        pg_by_hosp = {
            row[0]: row[1]
            for row in conn.execute(
                """
                SELECT hospital_anon_id, MAX(peer_group_key)
                FROM v_public_drg_benchmarks
                GROUP BY hospital_anon_id
                """
            ).fetchall()
        }
        for hid_anon, state, htype, own, teach, beds, wi, ccr in conn.execute(
            """
            SELECT
                hospital_anon_id, state, hospital_type, ownership,
                teaching_status, bed_count, wage_index, ccr
            FROM v_public_hospitals
            ORDER BY hospital_anon_id
            """
        ).fetchall():
            payload.hospitals_anon.append(
                (
                    hid_anon,
                    state,
                    htype,
                    own,
                    teach,
                    _compute_bed_tier(beds),
                    wi,
                    ccr,
                    pg_by_hosp.get(hid_anon),
                )
            )

        # 2. drg_catalog (non-sensitive MS-DRG clinical reference)
        for row in conn.execute(
            """
            SELECT
                ms_drg, description, mdc, relative_weight,
                gmlos, amlos, severity_family, severity_tier, is_target_drg
            FROM dim_drg_reference
            ORDER BY ms_drg
            """
        ).fetchall():
            payload.drg_catalog.append(tuple(row))

        # 3. drg_benchmarks (from v_public_drg_benchmarks + v_public_drg_rates)
        for row in conn.execute(
            """
            SELECT
                b.benchmark_id,
                b.hospital_anon_id,
                b.ms_drg,
                b.payer_name,
                r.plan_name,
                b.rate_category,
                b.peer_group_key,
                b.normalized_dollars_per_case,
                COALESCE(r.conversion_method, 'CASH_PRICE') AS conversion_method,
                CASE
                    WHEN r.conversion_method = 'PER_DIEM_X_GMLOS' AND r.conversion_multiplier > 0
                        THEN ROUND(b.normalized_dollars_per_case / r.conversion_multiplier, 2)
                    WHEN r.conversion_method = 'PCT_OF_CHARGES' AND r.conversion_multiplier > 0
                        THEN ROUND(r.conversion_multiplier * 100.0, 2)
                    ELSE b.normalized_dollars_per_case
                END AS raw_rate,
                r.conversion_multiplier,
                r.gross_charge,
                r.cash_price,
                r.estimated_cost,
                b.medicare_expected_payment,
                b.pct_of_medicare,
                b.wage_adj_dollars,
                b.wage_adjusted_peer_median,
                b.wage_adjusted_peer_mad,
                b.peer_robust_z,
                r.median_allowed_amount,
                r.allowed_p10,
                r.allowed_p90,
                r.claim_count
            FROM v_public_drg_benchmarks b
            LEFT JOIN v_public_drg_rates r ON b.rate_id = r.rate_id
            ORDER BY b.benchmark_id
            """
        ).fetchall():
            payload.drg_benchmarks.append(tuple(row))

        # 4. anomalies (from v_public_anomalies + v_public_drg_benchmarks + v_public_drg_rates)
        for row in conn.execute(
            """
            SELECT
                a.anomaly_id,
                a.hospital_anon_id,
                a.ms_drg,
                b.peer_group_key,
                a.payer_name,
                r.plan_name,
                a.anomaly_type,
                a.severity_score,
                a.ml_anomaly_score,
                a.explanation_text,
                a.root_cause_hypothesis,
                a.disclaimer,
                a.detection_method,
                a.confidence_boosted,
                b.normalized_dollars_per_case,
                b.wage_adj_dollars,
                b.wage_adjusted_peer_median,
                b.medicare_expected_payment,
                b.pct_of_medicare,
                b.peer_robust_z,
                COALESCE(r.conversion_method, 'CASH_PRICE') AS conversion_method,
                r.conversion_multiplier,
                r.conversion_formula,
                r.assumption_note,
                r.sensitivity_low_rate,
                r.sensitivity_high_rate
            FROM v_public_anomalies a
            LEFT JOIN v_public_drg_benchmarks b ON a.benchmark_id = b.benchmark_id
            LEFT JOIN v_public_drg_rates r ON a.rate_id = r.rate_id
            ORDER BY a.severity_score DESC, a.anomaly_id ASC
            """
        ).fetchall():
            (
                anom_id, hid_anon, ms_drg, pg_key, payer, plan, atype, sev_score,
                ml_score, expl, root_cause, disclaimer, det_method, boosted,
                norm_dollars, wage_adj, peer_med, mc_exp, pct_mc, robust_z,
                conv_method, conv_mult, conv_formula, assumption_note, sens_low, sens_high,
            ) = row
            stability = _compute_sensitivity_stability(norm_dollars, sens_low, sens_high, peer_med)
            math_trace = {
                "detection_method": det_method,
                "confidence_boosted": bool(boosted),
                "conversion_method": conv_method,
                "conversion_multiplier": conv_mult,
                "conversion_formula": conv_formula,
                "assumption_note": assumption_note,
                "normalized_dollars_per_case": norm_dollars,
                "sensitivity_low_rate": sens_low,
                "sensitivity_high_rate": sens_high,
                "wage_adj_dollars": wage_adj,
                "wage_adjusted_peer_median": peer_med,
                "medicare_benchmark": mc_exp,
                "pct_of_medicare": pct_mc,
                "peer_robust_z": robust_z,
                "ml_anomaly_score": ml_score,
                "disclaimer": disclaimer,
            }
            payload.anomalies.append(
                (
                    anom_id,
                    hid_anon,
                    ms_drg,
                    pg_key,
                    payer,
                    plan,
                    atype,
                    sev_score,
                    ml_score,
                    stability,
                    expl,
                    root_cause,
                    json.dumps(math_trace),
                )
            )

        # 5. quality_scorecard (from v_public_data_quality_scorecard + v_public_ingestion_stats + v_public_drg_rates)
        formats_by_hosp = {
            row[0]: row[1]
            for row in conn.execute(
                """
                SELECT hospital_anon_id, string_agg(DISTINCT schema_version, ', ')
                FROM v_public_ingestion_stats
                GROUP BY hospital_anon_id
                """
            ).fetchall()
        }
        mix_by_hosp: dict[str, dict[str, int]] = {}
        for hid_anon, cmethod, cnt in conn.execute(
            """
            SELECT hospital_anon_id, conversion_method, COUNT(*)
            FROM v_public_drg_rates
            GROUP BY hospital_anon_id, conversion_method
            """
        ).fetchall():
            mix_by_hosp.setdefault(hid_anon, {})[cmethod] = int(cnt)

        for row in conn.execute(
            """
            SELECT
                hospital_anon_id, state, hospital_type,
                total_drg_rows, valid_rows, quarantined_rows,
                pct_valid, pct_ghost_rates, pct_apr_drg_mixups,
                pct_missing_fields, pct_paid_integrity_errors, pct_with_2026_allowed
            FROM v_public_data_quality_scorecard
            ORDER BY hospital_anon_id
            """
        ).fetchall():
            hid_anon = row[0]
            payload.quality_scorecard.append(
                (
                    hid_anon,
                    row[1],
                    row[2],
                    formats_by_hosp.get(hid_anon, ""),
                    int(row[3] or 0),
                    int(row[4] or 0),
                    int(row[5] or 0),
                    row[6],
                    row[7],
                    row[8],
                    row[9],
                    row[10],
                    row[11],
                    json.dumps(mix_by_hosp.get(hid_anon, {})),
                )
            )
    finally:
        conn.close()

    return payload


def _open_postgres_connection(database_url: str) -> Any:
    """Open a DB-API connection using psycopg (v3) or psycopg2."""
    norm_url = database_url.strip()
    if norm_url.startswith("postgres://"):
        norm_url = "postgresql://" + norm_url[len("postgres://") :]

    try:
        import psycopg  # type: ignore

        return psycopg.connect(norm_url)
    except ImportError:
        import psycopg2  # type: ignore

        return psycopg2.connect(norm_url)


def apply_postgres_schema(pg_conn: Any) -> None:
    """Create Postgres tables and performance indexes idempotently."""
    cur = pg_conn.cursor()
    try:
        for stmt in POSTGRES_DDL_STATEMENTS:
            cur.execute(stmt)
        for idx_stmt in POSTGRES_INDEX_STATEMENTS:
            cur.execute(idx_stmt)
    finally:
        cur.close()


def sync_payload_to_postgres(
    payload: PostgresSyncPayload,
    pg_conn: Any,
    *,
    seed_unreviewed: bool = True,
) -> PostgresSyncSummary:
    """
    Idempotently replace analytical Postgres tables while preserving auditor_reviews.
    Works within a single transaction.
    """
    apply_postgres_schema(pg_conn)
    cur = pg_conn.cursor()
    summary = PostgresSyncSummary()
    try:
        # Preserve existing auditor_reviews by never truncating/deleting auditor_reviews
        cur.execute("SELECT COUNT(*) FROM auditor_reviews")
        summary.auditor_reviews_preserved = int(cur.fetchone()[0])

        for tbl in ("anomalies", "drg_benchmarks", "quality_scorecard", "drg_catalog", "hospitals_anon"):
            cur.execute(f"DELETE FROM {tbl}")

        if payload.hospitals_anon:
            cur.executemany(
                """
                INSERT INTO hospitals_anon (
                    hospital_anon_id, state, hospital_type, ownership,
                    teaching_status, bed_tier, wage_index, ccr, peer_group
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                payload.hospitals_anon,
            )
            summary.hospitals_anon = len(payload.hospitals_anon)

        if payload.drg_catalog:
            cur.executemany(
                """
                INSERT INTO drg_catalog (
                    ms_drg, description, mdc, relative_weight,
                    gmlos, amlos, severity_family, severity_tier, is_top_drg
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                payload.drg_catalog,
            )
            summary.drg_catalog = len(payload.drg_catalog)

        if payload.drg_benchmarks:
            cur.executemany(
                """
                INSERT INTO drg_benchmarks (
                    benchmark_id, hospital_anon_id, ms_drg, payer_name, plan_name,
                    rate_category, peer_group, normalized_dollars_per_case,
                    conversion_method, raw_rate, conversion_multiplier,
                    gross_charge, cash_price, estimated_cost, medicare_benchmark,
                    pct_of_medicare, wage_adj_dollars, peer_median, peer_mad,
                    peer_robust_z, median_allowed_2026, p10_allowed_2026,
                    p90_allowed_2026, claim_count_2026
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                """,
                payload.drg_benchmarks,
            )
            summary.drg_benchmarks = len(payload.drg_benchmarks)

        if payload.anomalies:
            cur.executemany(
                """
                INSERT INTO anomalies (
                    id, hospital_anon_id, ms_drg, peer_group, payer_name, plan_name,
                    anomaly_type, severity_score, ml_anomaly_score,
                    sensitivity_stability_score, explanation_text,
                    root_cause_hypothesis, math_trace_json
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                payload.anomalies,
            )
            summary.anomalies = len(payload.anomalies)

            if seed_unreviewed:
                before_cnt = summary.auditor_reviews_preserved
                cur.executemany(
                    """
                    INSERT INTO auditor_reviews (anomaly_id, review_status)
                    VALUES (%s, 'unreviewed')
                    ON CONFLICT (anomaly_id) DO NOTHING
                    """,
                    [(row[0],) for row in payload.anomalies],
                )
                cur.execute("SELECT COUNT(*) FROM auditor_reviews")
                after_cnt = int(cur.fetchone()[0])
                summary.auditor_reviews_seeded = max(0, after_cnt - before_cnt)

        if payload.quality_scorecard:
            cur.executemany(
                """
                INSERT INTO quality_scorecard (
                    hospital_anon_id, state, hospital_type, schema_formats,
                    total_drg_rows, valid_rows, quarantined_rows, pct_valid,
                    ghost_rate_pct, apr_drg_mixup_pct, missing_field_pct,
                    paid_integrity_error_pct, pct_with_2026_allowed,
                    conversion_method_mix_json
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                payload.quality_scorecard,
            )
            summary.quality_scorecard = len(payload.quality_scorecard)

        pg_conn.commit()
    except Exception:
        pg_conn.rollback()
        raise
    finally:
        cur.close()

    logger.info(
        "Postgres sync complete: hospitals_anon=%d drg_catalog=%d drg_benchmarks=%d anomalies=%d quality_scorecard=%d auditor_reviews_preserved=%d auditor_reviews_seeded=%d",
        summary.hospitals_anon,
        summary.drg_catalog,
        summary.drg_benchmarks,
        summary.anomalies,
        summary.quality_scorecard,
        summary.auditor_reviews_preserved,
        summary.auditor_reviews_seeded,
    )
    return summary


def sync_duckdb_to_postgres(
    db_path: Path | str | None = None,
    *,
    database_url: str | None = None,
    seed_unreviewed: bool = True,
) -> PostgresSyncSummary:
    """Extract anonymized outputs from DuckDB and sync them to Cloud Postgres via DATABASE_URL."""
    target_url = (database_url or os.getenv("DATABASE_URL") or "").strip()
    if not target_url:
        raise ValueError("DATABASE_URL environment variable or database_url argument is required.")

    target_db = Path(db_path) if db_path is not None else get_settings().duckdb_path
    payload = extract_anonymized_payload(target_db)
    pg_conn = _open_postgres_connection(target_url)
    try:
        return sync_payload_to_postgres(payload, pg_conn, seed_unreviewed=seed_unreviewed)
    finally:
        pg_conn.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Sync anonymized DuckDB tables to Cloud Postgres.")
    parser.add_argument("--db-path", type=Path, default=None)
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--no-seed-reviews", action="store_true")
    args = parser.parse_args()

    summary = sync_duckdb_to_postgres(
        db_path=args.db_path,
        database_url=args.database_url,
        seed_unreviewed=not args.no_seed_reviews,
    )
    print(summary.model_dump_json(indent=2))


if __name__ == "__main__":
    main()

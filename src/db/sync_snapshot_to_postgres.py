"""Seed Cloud Postgres (Neon / Supabase) from the anonymized public_snapshot.json.

Useful when data/medirate.duckdb has not been rebuilt locally yet. Reuses the exact
DDL schema and indexes from src.db.sync_to_postgres, uploads in fast batches, and
preserves any existing auditor_reviews rows.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from src.db.sync_to_postgres import (
    PostgresSyncSummary,
    _open_postgres_connection,
    apply_postgres_schema,
)

DEFAULT_SNAPSHOT_PATH = Path("web/src/data/public_snapshot.json")
DEFAULT_ENV_LOCAL_PATH = Path("web/.env.local")


def _load_database_url(explicit_url: str | None = None, env_file: Path = DEFAULT_ENV_LOCAL_PATH) -> str:
    if explicit_url and explicit_url.strip():
        return explicit_url.strip()
    env_url = (os.getenv("DATABASE_URL") or "").strip()
    if env_url:
        return env_url
    if env_file.exists():
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or not line.startswith("DATABASE_URL="):
                continue
            value = line.split("=", 1)[1].strip().strip('"').strip("'")
            if value:
                return value
    raise ValueError("DATABASE_URL not found in environment or web/.env.local.")


def _bulk_insert(cur: Any, sql_prefix: str, rows: list[tuple[Any, ...]], page_size: int = 500) -> None:
    if not rows:
        return
    try:
        from psycopg2.extras import execute_values

        execute_values(cur, sql_prefix, rows, page_size=page_size)
    except ImportError:
        placeholders = ", ".join(["%s"] * len(rows[0]))
        cur.executemany(f"{sql_prefix} ({placeholders})", rows)


def sync_snapshot_to_postgres(
    snapshot_path: Path = DEFAULT_SNAPSHOT_PATH,
    *,
    database_url: str | None = None,
    seed_unreviewed: bool = True,
) -> PostgresSyncSummary:
    if not snapshot_path.exists():
        raise FileNotFoundError(f"Snapshot not found: {snapshot_path}")

    target_url = _load_database_url(database_url)
    data = json.loads(snapshot_path.read_text(encoding="utf-8"))

    hospitals = [
        (
            r.get("hospital_anon_id"),
            r.get("state"),
            r.get("hospital_type"),
            r.get("ownership"),
            r.get("teaching_status"),
            r.get("bed_tier"),
            r.get("wage_index"),
            r.get("ccr"),
            r.get("peer_group"),
        )
        for r in data.get("hospitals_anon", [])
    ]
    catalog = [
        (
            r.get("ms_drg"),
            r.get("description"),
            r.get("mdc"),
            r.get("relative_weight"),
            r.get("gmlos"),
            r.get("amlos"),
            r.get("severity_family"),
            r.get("severity_tier"),
            bool(r.get("is_top_drg", False)),
        )
        for r in data.get("drg_catalog", [])
    ]
    benchmarks = [
        (
            r.get("benchmark_id"),
            r.get("hospital_anon_id"),
            r.get("ms_drg"),
            r.get("payer_name"),
            r.get("plan_name"),
            r.get("rate_category") or "commercial",
            r.get("peer_group") or "",
            r.get("normalized_dollars_per_case"),
            r.get("conversion_method"),
            r.get("raw_rate"),
            r.get("conversion_multiplier"),
            r.get("gross_charge"),
            r.get("cash_price"),
            r.get("estimated_cost"),
            r.get("medicare_benchmark"),
            r.get("pct_of_medicare"),
            r.get("wage_adj_dollars"),
            r.get("peer_median"),
            r.get("peer_mad"),
            r.get("peer_robust_z"),
            r.get("median_allowed_2026"),
            r.get("p10_allowed_2026"),
            r.get("p90_allowed_2026"),
            r.get("claim_count_2026"),
        )
        for r in data.get("drg_benchmarks", [])
    ]
    anomalies = [
        (
            r.get("id"),
            r.get("hospital_anon_id"),
            r.get("ms_drg"),
            r.get("peer_group"),
            r.get("payer_name"),
            r.get("plan_name"),
            r.get("anomaly_type"),
            r.get("severity_score"),
            r.get("ml_anomaly_score"),
            r.get("sensitivity_stability_score"),
            r.get("explanation_text"),
            r.get("root_cause_hypothesis"),
            r.get("math_trace_json") or "{}",
        )
        for r in data.get("anomalies", [])
    ]
    quality = [
        (
            r.get("hospital_anon_id"),
            r.get("state"),
            r.get("hospital_type"),
            r.get("schema_formats"),
            int(r.get("total_drg_rows") or 0),
            int(r.get("valid_rows") or 0),
            int(r.get("quarantined_rows") or 0),
            r.get("pct_valid"),
            r.get("ghost_rate_pct"),
            r.get("apr_drg_mixup_pct"),
            r.get("missing_field_pct"),
            r.get("paid_integrity_error_pct"),
            r.get("pct_with_2026_allowed"),
            r.get("conversion_method_mix_json") or "{}",
        )
        for r in data.get("quality_scorecard", [])
    ]

    pg_conn = _open_postgres_connection(target_url)
    summary = PostgresSyncSummary()
    try:
        apply_postgres_schema(pg_conn)
        cur = pg_conn.cursor()
        try:
            cur.execute("SELECT COUNT(*) FROM auditor_reviews")
            summary.auditor_reviews_preserved = int(cur.fetchone()[0])

            for tbl in ("anomalies", "drg_benchmarks", "quality_scorecard", "drg_catalog", "hospitals_anon"):
                cur.execute(f"DELETE FROM {tbl}")

            _bulk_insert(
                cur,
                """
                INSERT INTO hospitals_anon (
                    hospital_anon_id, state, hospital_type, ownership,
                    teaching_status, bed_tier, wage_index, ccr, peer_group
                ) VALUES %s
                """,
                hospitals,
            )
            summary.hospitals_anon = len(hospitals)

            _bulk_insert(
                cur,
                """
                INSERT INTO drg_catalog (
                    ms_drg, description, mdc, relative_weight,
                    gmlos, amlos, severity_family, severity_tier, is_top_drg
                ) VALUES %s
                """,
                catalog,
            )
            summary.drg_catalog = len(catalog)

            _bulk_insert(
                cur,
                """
                INSERT INTO drg_benchmarks (
                    benchmark_id, hospital_anon_id, ms_drg, payer_name, plan_name,
                    rate_category, peer_group, normalized_dollars_per_case,
                    conversion_method, raw_rate, conversion_multiplier,
                    gross_charge, cash_price, estimated_cost, medicare_benchmark,
                    pct_of_medicare, wage_adj_dollars, peer_median, peer_mad,
                    peer_robust_z, median_allowed_2026, p10_allowed_2026,
                    p90_allowed_2026, claim_count_2026
                ) VALUES %s
                """,
                benchmarks,
            )
            summary.drg_benchmarks = len(benchmarks)

            _bulk_insert(
                cur,
                """
                INSERT INTO anomalies (
                    id, hospital_anon_id, ms_drg, peer_group, payer_name, plan_name,
                    anomaly_type, severity_score, ml_anomaly_score,
                    sensitivity_stability_score, explanation_text,
                    root_cause_hypothesis, math_trace_json
                ) VALUES %s
                """,
                anomalies,
            )
            summary.anomalies = len(anomalies)

            if seed_unreviewed and anomalies:
                before_cnt = summary.auditor_reviews_preserved
                _bulk_insert(
                    cur,
                    """
                    INSERT INTO auditor_reviews (anomaly_id, review_status)
                    VALUES %s
                    ON CONFLICT (anomaly_id) DO NOTHING
                    """,
                    [(row[0], "unreviewed") for row in anomalies],
                )
                cur.execute("SELECT COUNT(*) FROM auditor_reviews")
                after_cnt = int(cur.fetchone()[0])
                summary.auditor_reviews_seeded = max(0, after_cnt - before_cnt)

            _bulk_insert(
                cur,
                """
                INSERT INTO quality_scorecard (
                    hospital_anon_id, state, hospital_type, schema_formats,
                    total_drg_rows, valid_rows, quarantined_rows, pct_valid,
                    ghost_rate_pct, apr_drg_mixup_pct, missing_field_pct,
                    paid_integrity_error_pct, pct_with_2026_allowed,
                    conversion_method_mix_json
                ) VALUES %s
                """,
                quality,
            )
            summary.quality_scorecard = len(quality)

            pg_conn.commit()
        except Exception:
            pg_conn.rollback()
            raise
        finally:
            cur.close()
    finally:
        pg_conn.close()

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Cloud Postgres from web/src/data/public_snapshot.json")
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT_PATH)
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--no-seed-reviews", action="store_true")
    args = parser.parse_args()

    summary = sync_snapshot_to_postgres(
        snapshot_path=args.snapshot,
        database_url=args.database_url,
        seed_unreviewed=not args.no_seed_reviews,
    )
    print(summary.model_dump_json(indent=2))


if __name__ == "__main__":
    main()

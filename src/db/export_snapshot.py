"""Export strictly anonymized v_public_* DuckDB analytics to web/src/data/public_snapshot.json."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config.settings import get_settings
from src.db.schema import get_connection, initialize_database
from src.db.sync_to_postgres import extract_anonymized_payload

DEFAULT_SNAPSHOT_PATH = Path("web/src/data/public_snapshot.json")


def _rows_to_dicts(columns: tuple[str, ...], rows: list[tuple[Any, ...]]) -> list[dict[str, Any]]:
    return [dict(zip(columns, row)) for row in rows]


def _verify_zero_pii_leakage(serialized: str, db_path: Path | str | None = None) -> None:
    """Ensure no real hospital name or CCN from dim_hospitals leaks into the snapshot JSON."""
    conn = get_connection(db_path, read_only=True)
    try:
        sensitive = conn.execute(
            "SELECT ccn, hospital_name FROM dim_hospitals WHERE ccn IS NOT NULL OR hospital_name IS NOT NULL"
        ).fetchall()
    finally:
        conn.close()

    lowered = serialized.lower()
    for ccn, hospital_name in sensitive:
        if ccn and len(str(ccn).strip()) >= 5 and str(ccn).strip().lower() in lowered:
            raise ValueError(f"Privacy leak detected in snapshot: CCN {ccn}")
        if hospital_name and len(str(hospital_name).strip()) >= 6:
            name_clean = str(hospital_name).strip().lower()
            if name_clean in lowered:
                raise ValueError(f"Privacy leak detected in snapshot: hospital_name {hospital_name}")


def export_public_snapshot(
    db_path: Path | str | None = None,
    output_path: Path | str = DEFAULT_SNAPSHOT_PATH,
    max_benchmarks: int = 4000,
) -> dict[str, Any]:
    """Export anonymized public-safe DuckDB data into JSON for offline/demo Next.js rendering."""
    initialize_database(db_path)
    payload = extract_anonymized_payload(db_path)

    hospitals = _rows_to_dicts(
        (
            "hospital_anon_id",
            "state",
            "hospital_type",
            "ownership",
            "teaching_status",
            "bed_tier",
            "wage_index",
            "ccr",
            "peer_group",
        ),
        payload.hospitals_anon,
    )
    drg_catalog = _rows_to_dicts(
        (
            "ms_drg",
            "description",
            "mdc",
            "relative_weight",
            "gmlos",
            "amlos",
            "severity_family",
            "severity_tier",
            "is_top_drg",
        ),
        payload.drg_catalog,
    )
    benchmarks_all = _rows_to_dicts(
        (
            "benchmark_id",
            "hospital_anon_id",
            "ms_drg",
            "payer_name",
            "plan_name",
            "rate_category",
            "peer_group",
            "normalized_dollars_per_case",
            "conversion_method",
            "raw_rate",
            "conversion_multiplier",
            "gross_charge",
            "cash_price",
            "estimated_cost",
            "medicare_benchmark",
            "pct_of_medicare",
            "wage_adj_dollars",
            "peer_median",
            "peer_mad",
            "peer_robust_z",
            "median_allowed_2026",
            "p10_allowed_2026",
            "p90_allowed_2026",
            "claim_count_2026",
        ),
        payload.drg_benchmarks,
    )
    anomalies = _rows_to_dicts(
        (
            "id",
            "hospital_anon_id",
            "ms_drg",
            "peer_group",
            "payer_name",
            "plan_name",
            "anomaly_type",
            "severity_score",
            "ml_anomaly_score",
            "sensitivity_stability_score",
            "explanation_text",
            "root_cause_hypothesis",
            "math_trace_json",
        ),
        payload.anomalies,
    )
    quality_scorecard = _rows_to_dicts(
        (
            "hospital_anon_id",
            "state",
            "hospital_type",
            "schema_formats",
            "total_drg_rows",
            "valid_rows",
            "quarantined_rows",
            "pct_valid",
            "ghost_rate_pct",
            "apr_drg_mixup_pct",
            "missing_field_pct",
            "paid_integrity_error_pct",
            "pct_with_2026_allowed",
            "conversion_method_mix_json",
        ),
        payload.quality_scorecard,
    )

    # Prioritize top DRGs & anomalous benchmarks if total exceeds max_benchmarks
    if len(benchmarks_all) > max_benchmarks:
        top_drgs = {d["ms_drg"] for d in drg_catalog if d.get("is_top_drg")}
        anom_keys = {(a["hospital_anon_id"], a["ms_drg"], a["payer_name"]) for a in anomalies}
        prioritized = [
            b
            for b in benchmarks_all
            if b["ms_drg"] in top_drgs
            or (b["hospital_anon_id"], b["ms_drg"], b["payer_name"]) in anom_keys
        ]
        if len(prioritized) < max_benchmarks:
            seen = {b["benchmark_id"] for b in prioritized}
            for b in benchmarks_all:
                if b["benchmark_id"] not in seen:
                    prioritized.append(b)
                    if len(prioritized) >= max_benchmarks:
                        break
        benchmarks = prioritized[:max_benchmarks]
    else:
        benchmarks = benchmarks_all

    # Include catalog entries for referenced DRGs + top target DRGs
    referenced_drgs = {b["ms_drg"] for b in benchmarks} | {a["ms_drg"] for a in anomalies}
    catalog_filtered = [
        c for c in drg_catalog if c.get("is_top_drg") or c["ms_drg"] in referenced_drgs
    ]

    rows_with_2026 = sum(1 for b in benchmarks_all if b.get("median_allowed_2026") is not None)
    snapshot = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "data_provenance": "Real CMS FY2025 IPPS/Impact/Inpatient + Real Public Hospital MRFs (Anonymized)",
        "total_benchmarks_in_db": len(benchmarks_all),
        "snapshot_coverage": {
            "curated_hospitals_count": len(hospitals),
            "parsed_mrf_hospitals_count": len(quality_scorecard),
            "normalized_rows_in_db": len(benchmarks_all),
            "benchmarks_exported": len(benchmarks),
            "rows_with_2026_allowed": rows_with_2026,
        },
        "hospitals_anon": hospitals,
        "drg_catalog": catalog_filtered,
        "drg_benchmarks": benchmarks,
        "anomalies": anomalies,
        "quality_scorecard": quality_scorecard,
    }

    serialized = json.dumps(snapshot, separators=(",", ":"), default=str)
    _verify_zero_pii_leakage(serialized, db_path=db_path)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(serialized, encoding="utf-8")
    return {
        "path": str(out),
        "hospitals_anon": len(hospitals),
        "drg_catalog": len(catalog_filtered),
        "drg_benchmarks": len(benchmarks),
        "anomalies": len(anomalies),
        "quality_scorecard": len(quality_scorecard),
        "bytes": len(serialized.encode("utf-8")),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Export anonymized DuckDB snapshot JSON for Next.js frontend.")
    parser.add_argument("--db-path", type=Path, default=get_settings().duckdb_path)
    parser.add_argument("--output", type=Path, default=DEFAULT_SNAPSHOT_PATH)
    args = parser.parse_args()
    summary = export_public_snapshot(db_path=args.db_path, output_path=args.output)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()

"""Medicare IPPS and wage-adjusted peer benchmarking engine."""

from __future__ import annotations

import argparse
import hashlib
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from config.settings import get_settings
from src.db.schema import bulk_insert_tuples, get_connection, initialize_database


class BenchmarkSummary(BaseModel):
    """Summary counts for populated fact_drg_benchmarks rows."""

    commercial_rows_benchmarked: int = 0
    cash_rows_benchmarked: int = 0
    total_benchmarks_written: int = 0
    cms_actual_count: int = 0
    ipps_modeled_count: int = 0
    distinct_peer_groups: int = 0
    peer_group_sizes: dict[str, int] = Field(default_factory=dict)


def compute_medicare_expected_payment(
    *,
    relative_weight: float | None,
    wage_index: float | None,
    ime_factor: float | None = None,
    dsh_factor: float | None = None,
    base_rate: float = 6_624.0,
    labor_share: float = 0.676,
    cms_actual_payment: float | None = None,
    cms_discharges: int | None = None,
) -> tuple[float | None, str | None]:
    """Return (medicare_expected_payment, source_tag) preferring CMS_ACTUAL when discharges >= 11."""
    if (
        cms_actual_payment is not None
        and cms_actual_payment > 0
        and cms_discharges is not None
        and cms_discharges >= 11
    ):
        return round(float(cms_actual_payment), 2), "CMS_ACTUAL"

    if relative_weight is not None and relative_weight > 0:
        wi = float(wage_index) if (wage_index is not None and wage_index > 0) else 1.0
        ime = float(ime_factor) if (ime_factor is not None and ime_factor >= 0) else 0.0
        dsh = float(dsh_factor) if (dsh_factor is not None and dsh_factor >= 0) else 0.0
        hospital_base = base_rate * (labor_share * wi + (1.0 - labor_share)) * (1.0 + ime + dsh)
        return round(float(relative_weight) * hospital_base, 2), "IPPS_MODELED"

    return None, None


def compute_wage_adjusted_dollars(
    normalized_dollars: float,
    wage_index: float | None,
    labor_share: float = 0.676,
) -> float:
    """Remove geographic labor-wage variation from a $/case rate."""
    wi = float(wage_index) if (wage_index is not None and wage_index > 0) else 1.0
    factor = labor_share * wi + (1.0 - labor_share)
    return round(float(normalized_dollars) / factor, 2)


def _bed_tier(bed_count: int | None) -> str:
    if bed_count is None or bed_count <= 0:
        return "unknown_beds"
    if bed_count >= 300:
        return "large_300plus"
    if bed_count >= 100:
        return "medium_100_299"
    return "small_lt100"


def _urban_rural_tag(urban_rural: str | None, hospital_type: str | None, cbsa: str | None) -> str:
    if urban_rural and urban_rural.strip():
        return urban_rural.strip().lower()
    if hospital_type and "CRITICAL ACCESS" in hospital_type.upper():
        return "rural"
    if cbsa and cbsa.strip():
        return "urban"
    return "rural"


def assign_peer_groups(
    hospitals: list[dict[str, Any]],
    *,
    min_group_size: int = 3,
) -> dict[str, tuple[str, int]]:
    """
    Assign each hospital to a peer group of >= min_group_size hospitals using
    hierarchical fallback:
      1) state | hospital_type | teaching_status | urban_rural_bed_tier
      2) state | teaching_status
      3) state
      4) ALL_PEERS
    """
    tier_candidates: dict[str, list[str]] = {}
    counts_t1: dict[str, int] = defaultdict(int)
    counts_t2: dict[str, int] = defaultdict(int)
    counts_t3: dict[str, int] = defaultdict(int)

    for h in hospitals:
        hid = h["hospital_id"]
        state = str(h.get("state") or "UNK").upper()
        htype = str(h.get("hospital_type") or "Acute").strip()
        teach = str(h.get("teaching_status") or "Non-Teaching").strip()
        ur = _urban_rural_tag(h.get("urban_rural"), h.get("hospital_type"), h.get("cbsa"))
        bt = _bed_tier(h.get("bed_count"))

        k1 = f"{state}|{htype}|{teach}|{ur}_{bt}"
        k2 = f"{state}|{teach}"
        k3 = f"{state}"
        tier_candidates[hid] = [k1, k2, k3, "ALL_PEERS"]
        counts_t1[k1] += 1
        counts_t2[k2] += 1
        counts_t3[k3] += 1

    assigned_key: dict[str, str] = {}
    final_counts: dict[str, int] = defaultdict(int)
    for hid, keys in tier_candidates.items():
        k1, k2, k3, k4 = keys
        if counts_t1[k1] >= min_group_size:
            chosen = k1
        elif counts_t2[k2] >= min_group_size:
            chosen = k2
        elif counts_t3[k3] >= min_group_size:
            chosen = k3
        else:
            chosen = k4
        assigned_key[hid] = chosen
        final_counts[chosen] += 1

    return {hid: (key, final_counts[key]) for hid, key in assigned_key.items()}


def compute_robust_stats(values: list[float]) -> dict[str, float | None]:
    """Compute median, p25, p75, IQR, and MAD for a non-empty numeric series."""
    clean = [float(v) for v in values if v is not None and np.isfinite(v)]
    if not clean:
        return {
            "median": None,
            "p25": None,
            "p75": None,
            "iqr": None,
            "mad": None,
        }
    arr = np.asarray(clean, dtype=float)
    median = float(np.median(arr))
    p25 = float(np.percentile(arr, 25))
    p75 = float(np.percentile(arr, 75))
    iqr = float(p75 - p25)
    mad = float(np.median(np.abs(arr - median)))
    return {
        "median": round(median, 2),
        "p25": round(p25, 2),
        "p75": round(p75, 2),
        "iqr": round(iqr, 2),
        "mad": round(mad, 2),
    }


def compute_robust_z(
    value: float,
    median: float | None,
    mad: float | None,
    iqr: float | None,
) -> float | None:
    """Compute 0.6745 * (value - median) / MAD with IQR/floor fallback when MAD == 0."""
    if median is None:
        return None
    if value == median:
        return 0.0
    scale: float
    if mad is not None and mad > 0:
        scale = mad
    elif iqr is not None and iqr > 0:
        scale = iqr / 1.349
    else:
        scale = max(abs(median) * 0.05, 1.0)
    return round(0.6745 * (value - median) / scale, 4)


def populate_benchmarks(
    db_path: Path | str | None = None,
    *,
    min_peer_group_size: int | None = None,
) -> BenchmarkSummary:
    """Compute Medicare + wage-adjusted peer benchmarks and write fact_drg_benchmarks."""
    initialize_database(db_path)
    settings = get_settings()
    norm_cfg = settings.normalization
    min_group = min_peer_group_size or settings.anomalies.min_peer_group_size
    labor_share = norm_cfg.medicare_labor_share
    base_rate = norm_cfg.medicare_base_rate

    conn = get_connection(db_path)
    summary = BenchmarkSummary()
    try:
        # 1. Load hospital attributes
        hosp_rows = conn.execute(
            """
            SELECT
                hospital_id, ccn, state, cbsa, hospital_type,
                teaching_status, urban_rural, bed_count, wage_index, ccr,
                ime_factor, dsh_factor
            FROM dim_hospitals
            """
        ).fetchall()
        hosp_map: dict[str, dict[str, Any]] = {}
        for r in hosp_rows:
            hosp_map[r[0]] = {
                "hospital_id": r[0],
                "ccn": r[1],
                "state": r[2],
                "cbsa": r[3],
                "hospital_type": r[4],
                "teaching_status": r[5],
                "urban_rural": r[6],
                "bed_count": r[7],
                "wage_index": r[8],
                "ccr": r[9],
                "ime_factor": r[10],
                "dsh_factor": r[11],
            }

        # 2. Load DRG relative weights
        drg_weights = {
            r[0]: r[1]
            for r in conn.execute("SELECT ms_drg, relative_weight FROM dim_drg_reference").fetchall()
        }

        # 3. Load actual Medicare inpatient provider DRG payments (discharges >= 11 preferred)
        medicare_actual_map: dict[tuple[str, str], tuple[float, int]] = {}
        for ccn, drg, discharges, avg_med in conn.execute(
            """
            SELECT provider_ccn, ms_drg, discharges, avg_medicare_payments
            FROM dim_medicare_provider_drg
            WHERE avg_medicare_payments IS NOT NULL AND avg_medicare_payments > 0
            ORDER BY fiscal_year ASC
            """
        ).fetchall():
            medicare_actual_map[(ccn, drg)] = (float(avg_med), int(discharges or 0))

        # 4. Fetch normalized commercial rows
        norm_rows = conn.execute(
            """
            SELECT
                rate_id, hospital_id, ms_drg, payer_name,
                COALESCE(normalized_dollars_per_case, normalized_case_rate) AS norm_dollars,
                gross_charge, discounted_cash_price, estimated_cost
            FROM fact_drg_rates_normalized
            WHERE is_excluded_from_median = FALSE
            """
        ).fetchall()

        # Also collect unique cash prices per (hospital_id, ms_drg) from clean_mrf_drg + fact_drg_rates_normalized
        cash_candidates: dict[tuple[str, str], tuple[float, float | None, float | None]] = {}
        for hid, drg, cash_p, gross_p, est_cost in conn.execute(
            """
            SELECT
                hospital_id, ms_drg,
                MIN(discounted_cash_price) AS cash_p,
                MAX(gross_charge) AS gross_p,
                MAX(estimated_cost) AS est_cost
            FROM fact_drg_rates_normalized
            WHERE discounted_cash_price IS NOT NULL AND discounted_cash_price > 0
            GROUP BY hospital_id, ms_drg
            """
        ).fetchall():
            cash_candidates[(hid, drg)] = (float(cash_p), gross_p, est_cost)

        for hid, drg, cash_p, gross_p in conn.execute(
            """
            SELECT
                COALESCE(hospital_id, hospital_ccn, 'UNKNOWN') AS hid,
                ms_drg,
                MIN(standard_charge_dollar) AS cash_p,
                MAX(gross_charge) AS gross_p
            FROM clean_mrf_drg
            WHERE rate_type = 'cash' AND standard_charge_dollar IS NOT NULL AND standard_charge_dollar > 0
            GROUP BY hid, ms_drg
            """
        ).fetchall():
            if (hid, drg) not in cash_candidates:
                ccr_val = hosp_map.get(hid, {}).get("ccr")
                est_c = round(float(gross_p) * float(ccr_val), 2) if (gross_p and ccr_val) else None
                cash_candidates[(hid, drg)] = (float(cash_p), gross_p, est_c)

        # Determine active hospitals in dataset for peer group assignment
        active_hids = {r[1] for r in norm_rows} | {hid for hid, _ in cash_candidates}
        active_hosp_list = [
            hosp_map.get(
                hid,
                {
                    "hospital_id": hid,
                    "ccn": None,
                    "state": "UNK",
                    "cbsa": None,
                    "hospital_type": "Acute Care Hospitals",
                    "teaching_status": "Non-Teaching",
                    "urban_rural": None,
                    "bed_count": None,
                    "wage_index": 1.0,
                    "ccr": None,
                    "ime_factor": None,
                    "dsh_factor": None,
                },
            )
            for hid in sorted(active_hids)
        ]
        peer_assignments = assign_peer_groups(active_hosp_list, min_group_size=min_group)

        # Build unified working list (commercial + cash)
        working_items: list[dict[str, Any]] = []
        for rate_id, hid, ms_drg, payer_name, norm_dollars, gross_p, cash_p, est_cost in norm_rows:
            working_items.append(
                {
                    "benchmark_id": f"BM_{rate_id}",
                    "rate_id": rate_id,
                    "hospital_id": hid,
                    "ms_drg": ms_drg,
                    "payer_name": payer_name,
                    "rate_category": "commercial",
                    "norm_dollars": float(norm_dollars),
                    "estimated_cost": float(est_cost) if est_cost is not None else None,
                }
            )
        for (hid, ms_drg), (cash_val, _gross_p, est_cost) in sorted(cash_candidates.items()):
            cash_hash = hashlib.md5(f"CASH|{hid}|{ms_drg}".encode("utf-8")).hexdigest()
            working_items.append(
                {
                    "benchmark_id": f"BM_CASH_{cash_hash}",
                    "rate_id": f"CASH_{cash_hash}",
                    "hospital_id": hid,
                    "ms_drg": ms_drg,
                    "payer_name": "Discounted Cash",
                    "rate_category": "cash",
                    "norm_dollars": float(cash_val),
                    "estimated_cost": float(est_cost) if est_cost is not None else None,
                }
            )

        # Compute per-row Medicare benchmark, pct_of_medicare, markup_over_cost, and wage_adj_dollars
        for item in working_items:
            hid = item["hospital_id"]
            hmeta = hosp_map.get(hid, {})
            ccn = hmeta.get("ccn")
            wi = hmeta.get("wage_index")
            cms_actual, cms_disc = medicare_actual_map.get((ccn, item["ms_drg"]), (None, None)) if ccn else (None, None)

            mc_expected, mc_source = compute_medicare_expected_payment(
                relative_weight=drg_weights.get(item["ms_drg"]),
                wage_index=wi,
                ime_factor=hmeta.get("ime_factor"),
                dsh_factor=hmeta.get("dsh_factor"),
                base_rate=base_rate,
                labor_share=labor_share,
                cms_actual_payment=cms_actual,
                cms_discharges=cms_disc,
            )
            pct_mc = (
                round((item["norm_dollars"] / mc_expected) * 100.0, 2)
                if (mc_expected is not None and mc_expected > 0)
                else None
            )
            markup = (
                round(item["norm_dollars"] / item["estimated_cost"], 4)
                if (item["estimated_cost"] is not None and item["estimated_cost"] > 0)
                else None
            )
            wage_adj = compute_wage_adjusted_dollars(item["norm_dollars"], wi, labor_share=labor_share)
            pg_key, pg_size = peer_assignments.get(hid, ("ALL_PEERS", len(active_hosp_list)))

            item["peer_group_key"] = pg_key
            item["peer_group_size"] = pg_size
            item["medicare_expected_payment"] = mc_expected
            item["medicare_benchmark_source"] = mc_source
            item["pct_of_medicare"] = pct_mc
            item["markup_over_cost"] = markup
            item["wage_adjusted_rate"] = wage_adj

            if mc_source == "CMS_ACTUAL":
                summary.cms_actual_count += 1
            elif mc_source == "IPPS_MODELED":
                summary.ipps_modeled_count += 1

        # Group values for (peer_group, ms_drg, rate_category) and (ms_drg, rate_category) overall
        pg_raw: dict[tuple[str, str, str], list[float]] = defaultdict(list)
        pg_wadj: dict[tuple[str, str, str], list[float]] = defaultdict(list)
        pg_pctmc: dict[tuple[str, str, str], list[float]] = defaultdict(list)

        all_wadj: dict[tuple[str, str], list[float]] = defaultdict(list)
        all_pctmc: dict[tuple[str, str], list[float]] = defaultdict(list)

        for item in working_items:
            k_pg = (item["peer_group_key"], item["ms_drg"], item["rate_category"])
            k_all = (item["ms_drg"], item["rate_category"])
            pg_raw[k_pg].append(item["norm_dollars"])
            pg_wadj[k_pg].append(item["wage_adjusted_rate"])
            all_wadj[k_all].append(item["wage_adjusted_rate"])
            if item["pct_of_medicare"] is not None:
                pg_pctmc[k_pg].append(item["pct_of_medicare"])
                all_pctmc[k_all].append(item["pct_of_medicare"])

        pg_raw_stats = {k: compute_robust_stats(v) for k, v in pg_raw.items()}
        pg_wadj_stats = {k: compute_robust_stats(v) for k, v in pg_wadj.items()}
        pg_pctmc_stats = {k: compute_robust_stats(v) for k, v in pg_pctmc.items()}
        all_wadj_stats = {k: compute_robust_stats(v) for k, v in all_wadj.items()}
        all_pctmc_stats = {k: compute_robust_stats(v) for k, v in all_pctmc.items()}

        insert_rows: list[tuple[Any, ...]] = []
        for item in working_items:
            k_pg = (item["peer_group_key"], item["ms_drg"], item["rate_category"])
            k_all = (item["ms_drg"], item["rate_category"])

            rs_raw = pg_raw_stats[k_pg]
            rs_wadj = pg_wadj_stats[k_pg]
            rs_pct = pg_pctmc_stats.get(k_pg, {})
            rs_all_wadj = all_wadj_stats[k_all]
            rs_all_pct = all_pctmc_stats.get(k_all, {})

            p25_w = rs_wadj["p25"]
            p75_w = rs_wadj["p75"]
            iqr_w = rs_wadj["iqr"]
            med_w = rs_wadj["median"]
            mad_w = rs_wadj["mad"]

            iqr_low = round(p25_w - 1.5 * iqr_w, 2) if (p25_w is not None and iqr_w is not None) else None
            iqr_high = round(p75_w + 1.5 * iqr_w, 2) if (p75_w is not None and iqr_w is not None) else None
            robust_z = compute_robust_z(item["wage_adjusted_rate"], med_w, mad_w, iqr_w)
            dev_pct = (
                round(((item["wage_adjusted_rate"] - med_w) / med_w) * 100.0, 2)
                if (med_w is not None and med_w > 0)
                else None
            )

            insert_rows.append(
                (
                    item["benchmark_id"],
                    item["rate_id"],
                    item["hospital_id"],
                    item["ms_drg"],
                    item["payer_name"],
                    item["rate_category"],
                    item["peer_group_key"],
                    item["peer_group_size"],
                    item["norm_dollars"],
                    item["medicare_expected_payment"],
                    item["medicare_benchmark_source"],
                    item["pct_of_medicare"],
                    item["markup_over_cost"],
                    item["wage_adjusted_rate"],
                    rs_raw["median"],
                    rs_raw["p25"],
                    rs_raw["p75"],
                    rs_raw["iqr"],
                    rs_raw["mad"],
                    med_w,
                    p25_w,
                    p75_w,
                    iqr_w,
                    mad_w,
                    rs_pct.get("median"),
                    rs_pct.get("p25"),
                    rs_pct.get("p75"),
                    rs_pct.get("iqr"),
                    rs_pct.get("mad"),
                    rs_all_wadj["median"],
                    rs_all_wadj["p25"],
                    rs_all_wadj["p75"],
                    rs_all_wadj["iqr"],
                    rs_all_wadj["mad"],
                    rs_all_pct.get("median"),
                    iqr_low,
                    iqr_high,
                    robust_z,
                    robust_z,
                    dev_pct,
                )
            )
            if item["rate_category"] == "commercial":
                summary.commercial_rows_benchmarked += 1
            else:
                summary.cash_rows_benchmarked += 1

        conn.execute("DELETE FROM fact_drg_benchmarks")
        if insert_rows:
            bulk_insert_tuples(
                conn,
                "fact_drg_benchmarks",
                (
                    "benchmark_id", "rate_id", "hospital_id", "ms_drg", "payer_name", "rate_category",
                    "peer_group_key", "peer_group_size", "normalized_case_rate",
                    "medicare_expected_payment", "medicare_benchmark_source", "pct_of_medicare",
                    "markup_over_cost", "wage_adjusted_rate",
                    "peer_median_rate", "peer_q1_rate", "peer_q3_rate", "peer_iqr", "peer_mad",
                    "wage_adjusted_peer_median", "wage_adjusted_peer_p25", "wage_adjusted_peer_p75",
                    "wage_adjusted_peer_iqr", "wage_adjusted_peer_mad",
                    "pct_medicare_peer_median", "pct_medicare_peer_p25", "pct_medicare_peer_p75",
                    "pct_medicare_peer_iqr", "pct_medicare_peer_mad",
                    "overall_drg_median", "overall_drg_p25", "overall_drg_p75",
                    "overall_drg_iqr", "overall_drg_mad", "overall_pct_medicare_median",
                    "iqr_lower_bound", "iqr_upper_bound", "mad_z_score", "peer_robust_z",
                    "deviation_vs_peer_pct",
                ),
                insert_rows,
            )

        summary.total_benchmarks_written = len(insert_rows)
        pg_sizes = {key: size for _, (key, size) in peer_assignments.items()}
        summary.distinct_peer_groups = len(pg_sizes)
        summary.peer_group_sizes = pg_sizes
    finally:
        conn.close()

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Compute Medicare & wage-adjusted peer benchmarks.")
    parser.add_argument("--db-path", type=Path, default=None)
    parser.add_argument("--min-peer-size", type=int, default=3)
    args = parser.parse_args()

    res = populate_benchmarks(db_path=args.db_path, min_peer_group_size=args.min_peer_size)
    print(res.model_dump_json(indent=2))


if __name__ == "__main__":
    main()

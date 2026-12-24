"""Presentation outline generator structured around the 5 judging criteria."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

import polars as pl

from config.settings import PROJECT_ROOT, get_settings
from src.acquisition.curate_cohort import DEFAULT_MANIFEST_PATH, read_manifest_csv
from src.anomalies.explainer import LEAD_DISCLAIMER
from src.dashboard.data_access import (
    get_anomaly_explorer_rows,
    get_executive_kpis,
    get_quality_scorecard_and_mix,
    get_top_drg_landscape,
)

DEFAULT_OUTLINE_PATH = PROJECT_ROOT / "reports" / "PRESENTATION_OUTLINE.md"


def generate_presentation_outline(
    db_path: Path | str | None = None,
    *,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    output_path: Path = DEFAULT_OUTLINE_PATH,
) -> Path:
    """
    Generate reports/PRESENTATION_OUTLINE.md from v_public_* views and manifest peer stats.
    Never includes real hospital names or CCNs.
    """
    settings = get_settings()
    kpis = get_executive_kpis(db_path)
    top_drgs = get_top_drg_landscape(db_path)
    anomalies = get_anomaly_explorer_rows(db_path)
    scorecard, ingestion_stats, payment_mix = get_quality_scorecard_and_mix(db_path)

    manifest_rows = read_manifest_csv(manifest_path) if manifest_path.exists() else []
    state_counts = Counter(h.state for h in manifest_rows)
    bucket_counts = Counter(h.selection_bucket for h in manifest_rows)

    # Top-DRG summary lines for 871, 470, 291, 064 (plus any benchmarked DRGs)
    drg_rows_md: list[str] = []
    if not top_drgs.is_empty():
        for row in top_drgs.head(10).to_dicts():
            med_rate = f"${row['median_commercial_rate']:,.0f}" if row["median_commercial_rate"] is not None else "Pending MRF"
            med_mc = f"{row['median_pct_of_medicare']:.1f}%" if row["median_pct_of_medicare"] is not None else "Pending MRF"
            drg_rows_md.append(
                f"| `{row['ms_drg']}` | {row['drg_description']} | {med_rate} | {med_mc} | {row['anomaly_count']} |"
            )
    else:
        for item in settings.target_drg_catalog:
            if item.ms_drg in settings.primary_target_drgs:
                drg_rows_md.append(
                    f"| `{item.ms_drg}` | {item.label} | Pending MRF | Pending MRF | 0 |"
                )

    # Anonymized case studies from v_public_anomalies
    case_studies_md: list[str] = []
    if not anomalies.is_empty():
        for idx, row in enumerate(anomalies.head(5).to_dicts(), start=1):
            rate_str = f"${row['normalized_dollars_per_case']:,.0f}" if row.get("normalized_dollars_per_case") is not None else "N/A"
            peer_str = f"${row['wage_adjusted_peer_median']:,.0f}" if row.get("wage_adjusted_peer_median") is not None else "N/A"
            case_studies_md.append(
                f"- **Case Study {idx} (`{row['hospital_anon_id']}`, `{row['state']}` — MS-DRG `{row['ms_drg']}`, `{row['payer_name']}`):** "
                f"`{row['anomaly_type']}` (Severity `{row['severity_tier']}` / `{row['severity_score']}`). "
                f"Rate {rate_str} (`{row['conversion_method']}`) vs. wage-adjusted peer median {peer_str}. "
                f"*{row['explanation_text']}* Likely driver: `{row['root_cause_hypothesis']}`."
            )
    else:
        case_studies_md.append(
            "- *No MRF anomaly leads loaded in the active DuckDB yet; run streaming ingestion (`src/ingestion/`), "
            "`src/quality/validator.py`, `src/normalization/normalize_rates.py`, `src/benchmarks/compute_benchmarks.py`, "
            "and `src/anomalies/detector.py` to populate live anonymized case studies (`HOSP_001`..`HOSP_020`).*"
        )

    # Quality & payment mix highlights
    total_ingested = kpis["drg_rows_ingested"]
    total_valid = kpis["valid_rows"]
    stage1_rejected = kpis["stage1_rejected_rows"]
    total_normalized = kpis["normalized_rows"]
    stage2_unconvertible = kpis["stage2_unconvertible_rows"]
    total_quar = kpis["quarantined_rows"]
    rows_2026 = kpis["rows_with_2026_allowed"]
    parsed_hosp_count = kpis["hospitals_with_mrf"] or scorecard.height
    curated_hosp_count = len(manifest_rows) or kpis["hospitals_analyzed"]
    valid_pct = f"{(100.0 * total_valid / total_ingested):.2f}%" if total_ingested > 0 else "N/A"
    normalized_pct = f"{(100.0 * total_normalized / total_ingested):.1f}%" if total_ingested > 0 else "N/A"
    mix_summary = (
        ", ".join(
            f"`{r['conversion_method']}`: {r['total']}"
            for r in payment_mix.group_by("conversion_method")
            .agg(pl.col("rate_count").sum().alias("total"))
            .sort("total", descending=True)
            .to_dicts()
        )
        if not payment_mix.is_empty()
        else "Supports `CASE_RATE`, `PER_DIEM_X_GMLOS`, `PCT_OF_CHARGES`, and `ESTIMATED_ALLOWED`"
    )

    content = f"""# MediRate AI — Final Presentation Outline (Inpatient MS-DRG MRF Audit)

> **{LEAD_DISCLAIMER}**
> All findings and case studies below are strictly anonymized (`HOSP_001`, …) via DuckDB `v_public_*` views.

---

## 1. Cohort Rationale & Market Design

- **Two-State Contrast (`CA` vs. `TX`):** {len(manifest_rows) or kpis['hospitals_analyzed']} CMS-certified acute-care hospitals ({', '.join(f'`{k}`: {v}' for k, v in sorted(state_counts.items())) or 'CA & TX balanced cohort'}), contrasting high-wage California coastal/managed-care markets against moderate/lower-wage Texas markets with higher proprietary ownership share.
- **Peer Stratification:** Balanced across `academic_teaching` ({bucket_counts.get('academic_teaching', 0)}), `large_nonprofit` ({bucket_counts.get('large_nonprofit', 0)}), `for_profit` ({bucket_counts.get('for_profit', 0)}), and `rural_community` ({bucket_counts.get('rural_community', 0)}); federal VA/DoD facilities excluded (`45 CFR 180` scope).
- **Target MS-DRG Scope (`871`, `470`, `291`, `064` + Severity Ladders):** High-volume/high-spend medical and surgical DRGs (`871-872` Sepsis, `469-470` Joint Replacement, `291-293` Heart Failure, `064-066` Stroke/ICH) plus top cohort DRGs by Medicare spend and discharge volume.

## 2. Streaming Ingestion & Data Quality Engineering

- **Memory-Bounded Multi-GB Streaming (`< 500 MB` RAM):**
  - `src/ingestion/json_streamer.py`: Single-pass `ijson` + `ObjectBuilder` streaming (`standard_charge_information.item` and legacy arrays), filtering non-DRG codes on-the-fly and flushing 10,000-row ZSTD Parquet batches to `data/parquet_staging/`.
  - `src/ingestion/csv_streamer.py`: Streaming `csv.reader` auto-detecting CMS v2.0 2-row hospital banners vs. row-1 headers, dynamically unpivoting wide `standard_charge|<payer>|<plan>|<metric>` layouts, and logging peak RSS memory + throughput.
- **Deterministic Quarantine Gate (`src/quality/validator.py`):**
  - Zero silent drops: every row in `raw_mrf_drg` routes to either `clean_mrf_drg` or `mrf_quarantine`.
  - Rules enforced: Ghost/sentinel rates (`<= 0`, `$0.01`, `99999`–`999999999`, `1000000`, `% < 1` or `> 200`), `APR_DRG_CONTAMINATION` (`383-4`, 4-digit codes, APR wording disguised as `MS-DRG`), missing payer/rate fields, outpatient setting on DRGs, and 2026 quantile/claim-count integrity (`p10 > median > p90`, `claim_count <= 0`).
  - **Active DuckDB Telemetry (Exact Row Reconciliation):**
    - Raw DRG rows ingested (`raw_mrf_drg`): `{total_ingested:,}` across `{parsed_hosp_count}` ingested hospital MRFs (out of `{curated_hosp_count}` curated CA/TX manifest hospitals) and `{ingestion_stats.height}` schema partitions.
    - Stage 1 — Quality Validation Gate (`clean_mrf_drg`): `{total_valid:,}` passed (`{valid_pct}`), `{stage1_rejected:,}` rejected (ghost rates, APR-DRG mix-ups, missing fields).
    - Stage 2 — `$/Case` Normalization Gate (`fact_drg_rates_normalized`): `{total_normalized:,}` normalized (`{normalized_pct}`), `{stage2_unconvertible:,}` unconvertible quarantined (e.g., `algorithm`/`other` or `% of charges` lacking gross charge).
    - Total quarantined (`mrf_quarantine`, Stage 1 + Stage 2): `{total_quar:,}` (`{total_normalized:,} normalized + {total_quar:,} quarantined = {total_ingested:,} raw`; zero silent drops).
    - **2026 Actual Allowed Coverage:** `{rows_2026:,}` rows with populated `median/p10/p90` allowed quantiles in the active parsed dataset.

## 3. $/Case Normalization & Peer Benchmarking Methodology

- **Transparent `$/Case` Normalization (`src/normalization/normalize_rates.py`):**
  - `CASE_RATE`: direct contracted dollar amount (`multiplier = 1.0`).
  - `PER_DIEM_X_GMLOS`: `standard_charge_dollar × GMLOS` (joined to `dim_drg_reference`, with `min(2.0, gmlos)` low and `AMLOS` high sensitivity bounds).
  - `PCT_OF_CHARGES`: `(pct / 100) × gross_charge` (joining hospital MRF gross row or falling back to CMS `avg_covered_charges` tagged `FALLBACK_CMS_GROSS`; quarantined as `UNCONVERTIBLE_PCT_NO_GROSS` if absent).
  - `ESTIMATED_ALLOWED`: uses `estimated_allowed_amount` when present (`ESTIMATED_ALLOWED`) or quarantines as `UNCONVERTIBLE_METHOD`.
  - Preserves side-by-side `gross_charge`, `cash_price`, `estimated_cost = gross_charge × HCRIS CCR`, and 2026 allowed quantiles.
  - **Observed Method Mix:** {mix_summary}.
- **Medicare & Wage-Adjusted Peer Benchmarking (`src/benchmarks/compute_benchmarks.py`):**
  - Uses `CMS_ACTUAL` Medicare payments (`discharges >= 11`) or `IPPS_MODELED` (`relative_weight × base_rate × (0.676 × wage_index + 0.324) × (1 + IME + DSH)`).
  - Hierarchical peer groups (`>= 3` hospitals) + wage-index adjustment (`rate / (0.676 × wage_index + 0.324)`) + robust `median`, `IQR`, `MAD`, and `peer_robust_z` computed separately for `commercial` and `cash` rates.

## 4. Top-DRG Insights (`871`, `470`, `291`, `064`) & Anonymized Case Studies

- **Active Anomalies Flagged:** `{kpis['anomalies_flagged']}` total leads (`{kpis['high_priority_anomalies']}` High tier); median commercial `% of Medicare` = `{f"{kpis['median_pct_of_medicare']:.1f}%" if kpis['median_pct_of_medicare'] is not None else "N/A"}`.

| MS-DRG | Clinical Description | Median Commercial Rate | Median % of Medicare | Flags |
|---|---|---:|---:|---:|
{chr(10).join(drg_rows_md)}

### Anonymized Investigation Case Studies

{chr(10).join(case_studies_md)}

## 5. Investigation Next Steps & Audit Guardrails

1. **Contract & Chargemaster Verification:** For `PCT_OF_CHARGES` and `CHARGE_COST_DISCONNECT` leads, validate whether payer contracts include percent-of-charge stop-loss caps or lesser-of clauses omitted from MRF tables.
2. **Severity-Ladder Remediation:** Audit `DRG_SEVERITY_INVERSION` pairs (`MCC` priced below `CC` or `Without CC/MCC`) with hospital managed-care contracting teams to distinguish fee-schedule typos from carve-out logic.
3. **2026 Claims Reconciliation:** Inspect `PAID_CONTRACTED_DIVERGENCE` and `STOP_LOSS_DISPERSION` (`claim_count >= 11`) leads against actual adjudicated claims to confirm outlier threshold triggers.
4. **Governance & Privacy Discipline:** Keep all public reporting strictly bound to `v_public_*` anonymized views (`hospital_anon_id` only) and uphold the lead guardrail: *{LEAD_DISCLAIMER}*

### Data Coverage & Known Limitations

- **MRF Cohort Coverage (`{parsed_hosp_count}` Ingested / `{curated_hosp_count}` Curated):** All `{curated_hosp_count}` CA/TX hospitals are loaded in the CMS reference layer (`dim_hospitals` / `dim_medicare_provider_drg`). `{parsed_hosp_count}` full hospital MRFs (`{total_ingested:,}` DRG rows) were parsed end-to-end; remaining manifest slots are deferred due to multi-GB index-deferred files, missing direct URLs, or WAF restrictions.
- **2026 Actual Allowed Amounts (`{rows_2026:,}` Populated Real Rows):** The ingestion schema, DuckDB views, Next.js `/drg-explorer`, `/sandbox`, and `/inspector` fully support 2026 `median`, `P10`, `P90`, and `claim_count` fields, while the sampled real public files analyzed here publish blank or `count=0` allowed quantiles.
- **Offline Web Snapshot Sampling:** `web/src/data/public_snapshot.json` exports a prioritized representative subset (up to `4,000` benchmarks, including all `{kpis['anomalies_flagged']}` anomalies) when Postgres (`DATABASE_URL`) is not configured.
"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate reports/PRESENTATION_OUTLINE.md")
    parser.add_argument("--db-path", type=Path, default=None)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTLINE_PATH)
    args = parser.parse_args()

    out = generate_presentation_outline(
        db_path=args.db_path,
        manifest_path=args.manifest,
        output_path=args.output,
    )
    print(f"Generated {out}")


if __name__ == "__main__":
    main()

# MediRate AI — Final Presentation Outline (Inpatient MS-DRG MRF Audit)

> **Investigation lead only — rate variation does not establish overpayment.**
> All findings and case studies below are strictly anonymized (`HOSP_001`, …) via DuckDB `v_public_*` views.

---

## 1. Cohort Rationale & Market Design

- **Two-State Contrast (`CA` vs. `TX`):** 20 CMS-certified acute-care hospitals (`CA`: 11, `TX`: 9), contrasting high-wage California coastal/managed-care markets against moderate/lower-wage Texas markets with higher proprietary ownership share.
- **Peer Stratification:** Balanced across `academic_teaching` (7), `large_nonprofit` (4), `for_profit` (5), and `rural_community` (4); federal VA/DoD facilities excluded (`45 CFR 180` scope).
- **Target MS-DRG Scope (`871`, `470`, `291`, `064` + Severity Ladders):** High-volume/high-spend medical and surgical DRGs (`871-872` Sepsis, `469-470` Joint Replacement, `291-293` Heart Failure, `064-066` Stroke/ICH) plus top cohort DRGs by Medicare spend and discharge volume.

## 2. Streaming Ingestion & Data Quality Engineering

- **Memory-Bounded Multi-GB Streaming (`< 500 MB` RAM):**
  - `src/ingestion/json_streamer.py`: Single-pass `ijson` + `ObjectBuilder` streaming (`standard_charge_information.item` and legacy arrays), filtering non-DRG codes on-the-fly and flushing 10,000-row ZSTD Parquet batches to `data/parquet_staging/`.
  - `src/ingestion/csv_streamer.py`: Streaming `csv.reader` auto-detecting CMS v2.0 2-row hospital banners vs. row-1 headers, dynamically unpivoting wide `standard_charge|<payer>|<plan>|<metric>` layouts, and logging peak RSS memory + throughput.
- **Deterministic Quarantine Gate (`src/quality/validator.py`):**
  - Zero silent drops: every row in `raw_mrf_drg` routes to either `clean_mrf_drg` or `mrf_quarantine`.
  - Rules enforced: Ghost/sentinel rates (`<= 0`, `$0.01`, `99999`–`999999999`, `1000000`, `% < 1` or `> 200`), `APR_DRG_CONTAMINATION` (`383-4`, 4-digit codes, APR wording disguised as `MS-DRG`), missing payer/rate fields, outpatient setting on DRGs, and 2026 quantile/claim-count integrity (`p10 > median > p90`, `claim_count <= 0`).
  - **Active DuckDB Telemetry (Exact Row Reconciliation):**
    - Raw DRG rows ingested (`raw_mrf_drg`): `98,956` across `6` ingested hospital MRFs (out of `20` curated CA/TX manifest hospitals) and `6` schema partitions.
    - Stage 1 — Quality Validation Gate (`clean_mrf_drg`): `98,928` passed (`99.97%`), `28` rejected (ghost rates, APR-DRG mix-ups, missing fields).
    - Stage 2 — `$/Case` Normalization Gate (`fact_drg_rates_normalized`): `73,827` normalized (`74.6%`), `25,101` unconvertible quarantined (e.g., `algorithm`/`other` or `% of charges` lacking gross charge).
    - Total quarantined (`mrf_quarantine`, Stage 1 + Stage 2): `25,129` (`73,827 normalized + 25,129 quarantined = 98,956 raw`; zero silent drops).
    - **2026 Actual Allowed Coverage:** `0` rows with populated `median/p10/p90` allowed quantiles in the active parsed dataset.

## 3. $/Case Normalization & Peer Benchmarking Methodology

- **Transparent `$/Case` Normalization (`src/normalization/normalize_rates.py`):**
  - `CASE_RATE`: direct contracted dollar amount (`multiplier = 1.0`).
  - `PER_DIEM_X_GMLOS`: `standard_charge_dollar × GMLOS` (joined to `dim_drg_reference`, with `min(2.0, gmlos)` low and `AMLOS` high sensitivity bounds).
  - `PCT_OF_CHARGES`: `(pct / 100) × gross_charge` (joining hospital MRF gross row or falling back to CMS `avg_covered_charges` tagged `FALLBACK_CMS_GROSS`; quarantined as `UNCONVERTIBLE_PCT_NO_GROSS` if absent).
  - `ESTIMATED_ALLOWED`: uses `estimated_allowed_amount` when present (`ESTIMATED_ALLOWED`) or quarantines as `UNCONVERTIBLE_METHOD`.
  - Preserves side-by-side `gross_charge`, `cash_price`, `estimated_cost = gross_charge × HCRIS CCR`, and 2026 allowed quantiles.
  - **Observed Method Mix:** `CASE_RATE`: 69008, `PER_DIEM_X_GMLOS`: 3853, `PCT_OF_CHARGES`: 966.
- **Medicare & Wage-Adjusted Peer Benchmarking (`src/benchmarks/compute_benchmarks.py`):**
  - Uses `CMS_ACTUAL` Medicare payments (`discharges >= 11`) or `IPPS_MODELED` (`relative_weight × base_rate × (0.676 × wage_index + 0.324) × (1 + IME + DSH)`).
  - Hierarchical peer groups (`>= 3` hospitals) + wage-index adjustment (`rate / (0.676 × wage_index + 0.324)`) + robust `median`, `IQR`, `MAD`, and `peer_robust_z` computed separately for `commercial` and `cash` rates.

## 4. Top-DRG Insights (`871`, `470`, `291`, `064`) & Anonymized Case Studies

- **Active Anomalies Flagged:** `487` total leads (`15` High tier); median commercial `% of Medicare` = `130.6%`.

| MS-DRG | Clinical Description | Median Commercial Rate | Median % of Medicare | Flags |
|---|---|---:|---:|---:|
| `001` | HEART TRANSPLANT OR IMPLANT OF HEART ASSIST SYSTEM WITH MCC | $362,897 | 113.3% | 0 |
| `470` | MAJOR HIP AND KNEE JOINT REPLACEMENT OR REATTACHMENT OF LOWER EXTREMITY WITHOUT MCC | $29,910 | 189.8% | 13 |
| `871` | SEPTICEMIA OR SEVERE SEPSIS WITHOUT MV >96 HOURS WITH MCC | $28,535 | 162.3% | 11 |
| `018` | CHIMERIC ANTIGEN RECEPTOR (CAR) T-CELL AND OTHER IMMUNOTHERAPIES | $530,623 | 129.7% | 0 |
| `003` | ECMO OR TRACHEOSTOMY WITH MV >96 HOURS OR PRINCIPAL DIAGNOSIS EXCEPT FACE, MOUTH AND NECK WITH MAJOR O.R. PROCEDURES | $260,812 | 126.8% | 0 |
| `927` | EXTENSIVE BURNS OR FULL THICKNESS BURNS WITH MV >96 HOURS WITH SKIN GRAFT | $245,084 | 106.2% | 0 |
| `007` | LUNG TRANSPLANT | $174,500 | 116.4% | 0 |
| `014` | ALLOGENEIC BONE MARROW TRANSPLANT | $192,131 | 115.4% | 0 |
| `002` | HEART TRANSPLANT OR IMPLANT OF HEART ASSIST SYSTEM WITHOUT MCC | $157,853 | 121.1% | 0 |
| `005` | LIVER TRANSPLANT WITH MCC OR INTESTINAL TRANSPLANT | $164,935 | 118.6% | 0 |

### Anonymized Investigation Case Studies

- **Case Study 1 (`HOSP_011`, `CA` — MS-DRG `192`, `Anthem Indemnity`):** `PEER_RATE_OUTLIER_HIGH` (Severity `High` / `100.0`). Rate $84,914 (`PCT_OF_CHARGES`) vs. wage-adjusted peer median $8,264. *HOSP_011 reports a normalized Anthem Indemnity rate of $84,914 for MS-DRG 192 via PCT_OF_CHARGES (21.11x Medicare, 2111% of Medicare), compared with a wage-adjusted peer median of $8,264. Its wage-adjusted rate of $65,075 sits at a robust z-score of +16.60 above comparable peers. Multivariate IsolationForest confirmed this pattern (ML score 100.0/100).* Likely driver: `Percent-of-charge contract + inflated chargemaster`.
- **Case Study 2 (`HOSP_011`, `CA` — MS-DRG `177`, `Anthem Indemnity`):** `PEER_RATE_OUTLIER_HIGH` (Severity `High` / `91.9`). Rate $183,238 (`PCT_OF_CHARGES`) vs. wage-adjusted peer median $21,970. *HOSP_011 reports a normalized Anthem Indemnity rate of $183,238 for MS-DRG 177 via PCT_OF_CHARGES (9.93x Medicare, 993% of Medicare), compared with a wage-adjusted peer median of $21,970. Its wage-adjusted rate of $140,426 sits at a robust z-score of +9.88 above comparable peers. Multivariate IsolationForest confirmed this pattern (ML score 97.8/100).* Likely driver: `Percent-of-charge contract + inflated chargemaster`.
- **Case Study 3 (`HOSP_011`, `CA` — MS-DRG `191`, `Anthem Indemnity`):** `PEER_RATE_OUTLIER_HIGH` (Severity `High` / `87.29`). Rate $89,152 (`PCT_OF_CHARGES`) vs. wage-adjusted peer median $11,852. *HOSP_011 reports a normalized Anthem Indemnity rate of $89,152 for MS-DRG 191 via PCT_OF_CHARGES (14.95x Medicare, 1495% of Medicare), compared with a wage-adjusted peer median of $11,852. Its wage-adjusted rate of $68,322 sits at a robust z-score of +8.96 above comparable peers. Multivariate IsolationForest confirmed this pattern (ML score 99.3/100).* Likely driver: `Percent-of-charge contract + inflated chargemaster`.
- **Case Study 4 (`HOSP_011`, `CA` — MS-DRG `064`, `Anthem Indemnity`):** `ML_MULTIVARIATE_OUTLIER` (Severity `High` / `84.0`). Rate $90,369 (`PCT_OF_CHARGES`) vs. wage-adjusted peer median $26,364. *HOSP_011 shows an unusual multivariate pricing profile for Anthem Indemnity on MS-DRG 064 at $90,369 (PCT_OF_CHARGES) (7.18x Medicare, 718% of Medicare) versus a wage-adjusted peer median of $26,364. IsolationForest scored this combination of Medicare multiple, peer z-score, payer spread, and cost markup as an outlier (ML score 84.0/100).* Likely driver: `Percent-of-charge contract + inflated chargemaster`.
- **Case Study 5 (`HOSP_011`, `CA` — MS-DRG `194`, `Anthem Indemnity`):** `PEER_RATE_OUTLIER_HIGH` (Severity `High` / `83.52`). Rate $79,294 (`PCT_OF_CHARGES`) vs. wage-adjusted peer median $11,330. *HOSP_011 reports a normalized Anthem Indemnity rate of $79,294 for MS-DRG 194 via PCT_OF_CHARGES (14.02x Medicare, 1402% of Medicare), compared with a wage-adjusted peer median of $11,330. Its wage-adjusted rate of $60,767 sits at a robust z-score of +8.20 above comparable peers. Multivariate IsolationForest confirmed this pattern (ML score 98.9/100).* Likely driver: `Percent-of-charge contract + inflated chargemaster`.

## 5. Investigation Next Steps & Audit Guardrails

1. **Contract & Chargemaster Verification:** For `PCT_OF_CHARGES` and `CHARGE_COST_DISCONNECT` leads, validate whether payer contracts include percent-of-charge stop-loss caps or lesser-of clauses omitted from MRF tables.
2. **Severity-Ladder Remediation:** Audit `DRG_SEVERITY_INVERSION` pairs (`MCC` priced below `CC` or `Without CC/MCC`) with hospital managed-care contracting teams to distinguish fee-schedule typos from carve-out logic.
3. **2026 Claims Reconciliation:** Inspect `PAID_CONTRACTED_DIVERGENCE` and `STOP_LOSS_DISPERSION` (`claim_count >= 11`) leads against actual adjudicated claims to confirm outlier threshold triggers.
4. **Governance & Privacy Discipline:** Keep all public reporting strictly bound to `v_public_*` anonymized views (`hospital_anon_id` only) and uphold the lead guardrail: *Investigation lead only — rate variation does not establish overpayment.*

### Data Coverage & Known Limitations

- **MRF Cohort Coverage (`6` Ingested / `20` Curated):** All `20` CA/TX hospitals are loaded in the CMS reference layer (`dim_hospitals` / `dim_medicare_provider_drg`). `6` full hospital MRFs (`3` `cms_v3_2026_json` + `3` `cms_v2_tall_csv`; `98,956` DRG rows) were parsed end-to-end; the remaining `14` manifest slots (`8` total verified direct URLs, `12` blank/deferred slots in `config/hospitals_manifest.csv`) are deferred due to multi-GB index-deferred files, missing direct URLs, or WAF restrictions.
- **2026 Actual Allowed Amounts (`0` Populated Real Rows):** The ingestion schema, DuckDB views, Next.js `/drg-explorer`, `/sandbox`, and `/inspector` fully support 2026 `median`, `P10`, `P90`, and `claim_count` fields, while the `6` sampled real public files analyzed here publish blank or `count=0` allowed quantiles.
- **Offline Web Snapshot Sampling:** `web/src/data/public_snapshot.json` exports a prioritized representative subset (`4,000` benchmarks out of `73,827` full normalized DuckDB rows, plus all `487` anomalies) when Postgres (`DATABASE_URL`) is not configured.

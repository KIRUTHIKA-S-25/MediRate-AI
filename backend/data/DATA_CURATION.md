# Data Curation & Methodology Notes (Problem Statement 2)

> **Important Transparency Notice:** No real hospital charges or Protected Health Information (PHI) are committed to this repository. Bundled sample datasets (`sample_ps2_drg_mrf.csv`, `sample_mrf.csv`, `sample_mrf.json`) are **clearly labelled synthetic demonstration data**. Teams should download real hospital MRFs (15–25 hospitals in 1–2 states) locally and stream-ingest them using `POST /api/ingest-local` or `backend/scripts/fetch_cms_data.py`.

## Public Data Sources Designed For

| Dataset | Official Public Source | Role in MediRate AI |
|---|---|---|
| Hospital Machine-Readable Files (MRFs) | Each hospital's public CMS price transparency URL (CSV/JSON) | Primary negotiated rate, gross charge, cash price, and 2026 actual allowed amount (median / p10 / p90 / claim count) source |
| CMS IPPS Table 5 | `cms.gov` Acute Inpatient PPS Final Rule | MS-DRG relative weights, geometric mean LOS (GMLOS), arithmetic mean LOS (AMLOS), and severity tiers (MCC / CC / w/o CC/MCC) |
| CMS Hospital General Information | `data.cms.gov` dataset `xubh-q36u` | Hospital type, ownership, state, region, teaching status, and CMS star rating for fair peer grouping |
| CMS Medicare Inpatient Hospitals by Provider & Service | `data.cms.gov` | Historical Medicare discharges and average Medicare payments by hospital and MS-DRG |
| HCRIS Cost Reports | `cms.gov` Hospital Cost Report Data | Cost-to-charge ratio (CCR) context for interpreting gross charge inflation |

## Bundled Demo Cohort (`sample_ps2_drg_mrf.csv`)

- **Scope:** 16 synthetic hospitals across 2 states (**CA** — West region, higher wage index `1.22–1.45`; **TX** — South region, lower wage index `0.90–1.01`).
- **Top MS-DRG Families Covered:**
  - `871 / 872` — Septicemia / Severe Sepsis (w/ MCC vs. w/o MCC)
  - `469 / 470` — Major Hip & Knee Joint Replacement (w/ MCC vs. w/o MCC)
  - `291 / 292 / 293` — Heart Failure & Shock (w/ MCC vs. w/ CC vs. w/o CC/MCC)
  - `064 / 065 / 066` — Intracranial Hemorrhage / Stroke (w/ MCC vs. w/ CC vs. w/o CC/MCC)
- **Deliberate Payment Integrity Test Scenarios Inserted:**
  - Mixed **payment methodologies** (`case_rate`, `per_diem`, `percent_of_charges`) normalized to `$/case`.
  - **2026 actual paid amounts** (`median_allowed_amount`, `allowed_p10`, `allowed_p90`, `claim_count`).
  - **Ghost / sentinel placeholder rates** (`$0`, `$0.01`, `$9,999,999`).
  - **APR-DRG vs. MS-DRG mix-up** record.
  - **Severity inversions** (more severe MCC DRG priced below less severe DRG in the same hospital & payer).
  - **Extreme charge-to-allowed inflation** (`gross_charge > 6× normalized case rate`).
  - **Exact duplicates** and **missing/invalid rate** rows.

## Normalization Assumptions (Explicitly Recorded per Row)

1. **Medicare Expected Payment (IPPS Approximation):**
   ```text
   medicare_expected = DRG_weight × (0.683 × base_rate × wage_index + 0.317 × base_rate)
   ```
   Using configurable national operating base rate (default `$6,624.00`, typical FY2025/2026 approximate standardized amount) and labor share `0.683`. Always surfaced as an **estimate** for benchmarking, not an exact claim-level Medicare repricing.
2. **Per Diem → $/Case:**
   ```text
   normalized_case_rate = per_diem_rate × GMLOS
   ```
   Uses CMS IPPS Table 5 GMLOS for the matching MS-DRG (or documented fallback `4.0` days if GMLOS is unavailable, flagged as `normalization_assumed=true`).
3. **Percent of Charges → $/Case:**
   ```text
   normalized_case_rate = (percent / 100) × gross_charge
   ```
   Automatically handles decimal ratios (`0.45` → `45%`) vs percentage points (`45` → `45%`). Excluded from `$/case` peer benchmarks if `gross_charge` is absent.
4. **Ghost / Sentinel Rates:**
   Values `≤ $0`, `≤ $1.00`, or `≥ $999,999` (e.g., `$999,999`, `$9,999,999`) are flagged `is_ghost_rate=true` and excluded from benchmark medians/quartiles so they never distort peer calculations, while remaining fully visible in the Data Quality & Anomaly audit views.

# MediRate AI

**Intelligent Healthcare Payment Anomaly Detection and Benchmarking Platform**  
*Problem Statement 2 (PS2): Payment Anomalies in Hospital MRFs, Focused on Top DRGs*

MediRate AI is a modular, full-stack healthcare payment integrity audit platform that ingests Hospital Machine-Readable Files (MRFs) and public CMS datasets, normalizes mixed payment methodologies onto a comparable **dollars-per-case (`$/case`)** basis, benchmarks negotiated rates against peers and **Medicare**, identifies statistical/ML/structural pricing anomalies, quantifies **financial exposure (`$ at Stake`)**, and supports a full **Auditor Disposition Workflow**.

> **Audit Guardrail & Responsible Presentation:** Flagged items represent **potential pricing deviations (leads for review)**, **not** proven overpayments or fraud. Real hospital names can be masked across every dashboard view, chart, and CSV export using the global **Anonymize** toggle (`Hospital 01`, `Hospital 02`…).
>
> **Data Provenance Transparency:** MediRate AI clearly separates **real public CMS data** (`Real Public CMS Data (SQLite DB)` banner) from **synthetic demonstration files** (`Synthetic Demonstration Data` banner). No PHI or licensed AMA CPT descriptions are included.

---

## Key Capabilities (v2.0 — PS2 Edition)

1. **Streaming / Chunked Ingestion (`ijson 3.6.0` + Pandas + Wide-CSV Unpivoter)**
   - Browser uploads stream to disk in `1 MB` chunks (up to `250 MB`).
   - `POST /api/ingest-local` streams **multi-GB local CSV/JSON files** directly from disk with optional MS-DRG code pre-filtering.
   - **Nested CMS JSON streaming:** Uses `ijson` (`use_float=True`) for both top-level JSON arrays and CMS root-wrapped `standard_charge_information.item` objects.
   - **CMS Wide-Format CSV Unpivoter:** Automatically detects `standard_charge|<payer>|<plan>|negotiated_dollar` (plus `methodology`, `negotiated_percentage`, `median_amount`, `10th_percentile`, `90th_percentile`, `count`) and unpivots into canonical tall rows chunk by chunk.
   - Handles alternate header aliases and detects CMS schema versions (`cms_v2_tall_csv`, `cms_v2_wide_unpivoted`, `cms_v3_2026_json`, etc.).

2. **PS2 Normalization & Data Quality Engine**
   - Converts **`case_rate`**, **`per_diem × GMLOS`**, and **`percent_of_charges × gross_charge`** onto a comparable `$/case` basis, storing the exact formula and assumption flag per row.
   - Supports **2026 MRF allowed-amount fields**: `gross_charge`, `discounted_cash_price`, `median_allowed_amount`, `allowed_p10`, `allowed_p90`, and `claim_count`.
   - Detects **ghost/sentinel placeholder rates** (`$0`, `≤ $1`, `≥ $999,999`, repeated-9s), **APR-DRG vs. MS-DRG code mix-ups**, missing fields, invalid numerics, and **exact duplicates** (never silently dropping separate contracts). Ghost and mix-up rows are excluded from benchmark medians while remaining visible in audit views.

3. **Real SQLite-Backed CMS Reference Database**
   - Replaces static CSV mocks with persistent SQLite tables managed via the **CMS Database** page or CLI (`backend/scripts/fetch_cms_data.py`):
     - `cms_hospital_info` — CMS Hospital General Information (CCN, city, state, type, ownership, CMS rating) with **exact CCN → state-scoped exact → state-scoped fuzzy matching** (`match_type` & `match_score`).
     - `cms_medicare_inpatient` — Real CMS Medicare Inpatient Hospitals by Provider & Service (discharges, covered charges, total payments, Medicare payments).
     - `cms_drg_weights` — CMS IPPS Table 5 MS-DRG relative weights, GMLOS, AMLOS, families, and severity ranks.
     - `cms_sync_log` — Full audit trail of every import/sync.

4. **Medicare & Fair Peer-Adjusted Benchmarking**
   - Uses **real SQLite `avg_medicare_payments`** when CCN + MS-DRG exists; otherwise approximates `DRG_weight × (0.683 × base_rate × wage_index + 0.317 × base_rate)`.
   - Computes **`% of Medicare`**, peer median, Q1, Q3, IQR, bounds, and deviation %.
   - Toggle between **Strict** comparability (`code + payer + billing_class + setting + currency`) and **Peer-Adjusted** grouping (`region + teaching_status`).

5. **Dual-Algorithm + Structural Anomaly Detection**
   - **Primary — IQR Statistical Test:** `IQR = Q3 − Q1`, `Lower = Q1 − 1.5 × IQR`, `Upper = Q3 + 1.5 × IQR` (with zero-IQR handling).
   - **Supplementary — Isolation Forest (`scikit-learn`):** Evaluates standardized `log(price / median)`, `|price / median − 1|`, and `log1p(price)` across comparable groups.
   - **PS2 Structural Rules:** **DRG Severity Inversions** (more severe `MCC`/`CC` tier priced below a less severe tier in the same hospital & payer), **Charge-to-Allowed Inflation (`≥ 6×`)**, **Ghost Rates**, and **APR-DRG Mix-ups**.
   - **Live False-Positive Controls:** Tune `IQR multiplier` (`1.5× / 2.0× / 3.0×`), `IF contamination` (`3% / 5% / 8% / 10%`), and `peer_adjust` directly in the UI.

6. **Financial Exposure (`$ at Stake`), Priority Tiering & Explainability**
   - Quantifies claim-weighted **`exposure_vs_median = max(0, rate − peer_median) × claims`** and **`exposure_vs_medicare = max(0, rate − 1.5 × medicare_expected) × claims`**.
   - Assigns **`High` / `Medium` / `Low` / `Info`** priority tiers and `priority_score` (0–100).
   - Deterministic evidence engine generates structured summaries, statistical thresholds, **root-cause hypotheses**, and comparability limitations (zero API key required; optional LLM adapter interface disabled by default).

7. **Interactive Storytelling Visualizations**
   - **Hospital-wise Price Comparison**, **Normal vs. Flagged Donut**, **Detection Signals Breakdown**, **Price Distribution Histogram**, **% of Estimated Medicare by DRG**, **Top MS-DRG Summary Table**.
   - **DRG Severity Ladder** (`w/o CC/MCC` → `w/ CC` → `w/ MCC`, inverted hospitals shown first).
   - **Contracted vs. Actual Paid Median Gap Chart** (with P10–P90 tooltips).

8. **Auditor Disposition Workflow & Audit Trail**
   - Reviewers mark each lead as **`Unreviewed`**, **`Under Review`**, **`Confirmed Lead`**, or **`False Positive`** with Reviewer Name and Notes.
   - Every change is recorded chronologically in SQLite `audit_disposition_log`, **preserved automatically across threshold re-runs**, filterable in the UI, and exported into the CSV Audit Report.

---

## Architecture

```
medirate-ai/
├── frontend/                              # React 18 + Vite + Tailwind CSS + Recharts + Axios
│   ├── src/
│   │   ├── charts/DashboardCharts.jsx     # Hospital comparison, % Medicare, Bounds, Severity Ladder, Paid-vs-Negotiated
│   │   ├── components/                    # Layout (Anonymize toggle & source banners), StatCard, Status/Priority/Disposition Badges
│   │   ├── pages/
│   │   │   ├── DashboardPage.jsx          # KPIs, $ at Stake, Top MS-DRGs, % Medicare, Priority Leads
│   │   │   ├── UploadPage.jsx             # Streaming upload, wide-CSV/nested-JSON, Multi-GB Local Path, Quality Preview
│   │   │   ├── BenchmarkPage.jsx          # Strict vs Peer-Adjusted, Medicare baseline, Severity Ladder & Gap charts
│   │   │   ├── AnomaliesPage.jsx          # False-positive controls, Priority/Disposition filters, Evidence & Review form
│   │   │   ├── CmsDatabasePage.jsx        # Real SQLite CMS table manager, CSV import, URL sync, sync audit log
│   │   │   └── ReportsPage.jsx            # Filtered anonymized CSV audit report export
│   │   ├── services/api.js                # Axios REST client
│   │   └── utils/format.js                # Currency, percent, number, date formatting
│   ├── package.json
│   └── vite.config.js                     # Proxies /api, /docs, /openapi.json → 127.0.0.1:8000
│
├── backend/                               # Python + FastAPI + Pandas + NumPy + Scikit-learn + ijson + SQLite
│   ├── app/
│   │   ├── api/routes.py                  # All REST endpoints
│   │   ├── models/database.py             # SQLite schema, additive migrations, CMS & disposition log tables
│   │   ├── schemas/models.py              # Pydantic request/response schemas
│   │   ├── services/
│   │   │   ├── ingestion_service.py       # Chunked CSV, wide-CSV unpivoter, ijson nested CMS JSON streaming
│   │   │   ├── ps2_normalization_service.py # $/case conversion, code-type/mix-up & ghost-rate detection
│   │   │   ├── cms_db_service.py          # SQLite CMS importers, URL sync, sync log, real-DB dataset loader
│   │   │   ├── cms_reference_service.py   # SQLite lookups + CCN / state-scoped fuzzy matching
│   │   │   ├── preprocessing_service.py   # Cleaning, batch-cached reference joins, exact dedup
│   │   │   ├── benchmark_service.py       # Strict & peer-adjusted benchmarking + Top DRG rollup
│   │   │   ├── anomaly_service.py         # IQR, IF, severity inversion, inflation, exposure, priority, dispositions
│   │   │   ├── explanation_service.py     # Deterministic evidence & root-cause hypotheses + optional LLM ABC
│   │   │   ├── ps2_charts_service.py      # DRG Severity Ladder & Paid-vs-Negotiated series
│   │   │   ├── dashboard_service.py       # Dynamic KPIs & chart aggregations
│   │   │   └── report_service.py          # Downloadable anonymized PS2 CSV audit reports
│   │   ├── utils/
│   │   │   ├── column_mapper.py           # Flexible MRF aliases & CMS schema-version detector
│   │   │   └── config.py                  # Thresholds, Medicare params, streaming limits, LLM env vars
│   │   └── main.py                        # FastAPI entrypoint, CORS, startup migrations & seeding
│   ├── data/
│   │   ├── DATA_CURATION.md               # Public sources, cohort rationale & normalization assumptions
│   │   ├── cms_ipps_reference.csv         # 10-DRG IPPS Table 5 reference snapshot
│   │   ├── cms_hospital_metadata.csv      # 16 synthetic CA/TX hospital snapshot (for demo cohort)
│   │   ├── sample_ps2_drg_mrf.csv         # 485-row synthetic PS2 MS-DRG demo MRF
│   │   ├── sample_mrf.csv                 # Legacy synthetic CPT demo CSV
│   │   └── sample_mrf.json                # Synthetic JSON demo with alternate header aliases
│   ├── scripts/
│   │   ├── fetch_cms_data.py              # Downloads public CMS CSVs & imports into SQLite
│   │   └── generate_ps2_sample.py         # Reproducibly builds sample_ps2_drg_mrf.csv
│   ├── tests/test_api.py                  # Automated API & pipeline tests
│   └── requirements.txt
│
├── README.md
└── .gitignore
```

---

## Real Public Data vs. Synthetic Demo Data

| SQLite Table / Dataset | Status & Provenance | How to Refresh |
|---|---|---|
| `cms_hospital_info` | **Real public data:** `5,432` US hospitals across 56 states/territories (CMS Hospital General Information mirror). | `python backend/scripts/fetch_cms_data.py` or **CMS Database** page CSV import |
| `cms_medicare_inpatient` | **Real public data (archive):** `22,887` rows across `3,213` US hospitals & 10 top MS-DRGs (public CMS Medicare Provider Charge Inpatient **FY2011 archive**; raw 29 MB CSV is gitignored). | Download latest FY2022–FY2025 CSV from `data.cms.gov` and upload in **CMS Database** page |
| `cms_drg_weights` | **Reference snapshot:** 10 top MS-DRGs (`064–066`, `291–293`, `469–470`, `871–872`). | Upload full ~760-row official FY2025/2026 IPPS Table 5 CSV in **CMS Database** page |
| Commercial Hospital MRFs | **Synthetic demo bundled:** `sample_ps2_drg_mrf.csv` (`485` rows) & `sample_mrf.csv`/`json`. | Download real hospital MRFs locally and ingest via **Data Upload** or **Stream Multi-GB Local MRF** (`POST /api/ingest-local`) |

> *Note:* Direct automated HTTP requests to `data.cms.gov` / `www.cms.gov` may return `HTTP 403` depending on network/WAF policy. The **CMS Database** page includes direct browser CSV upload so official files can be imported cleanly without bypassing any access control.

### Verified Real CA & TX Snapshot (`cms_medicare_inpatient`)
Analyzing **3,714 real California & Texas hospital-DRG records** (`569` real hospitals, top 10 MS-DRGs, CCN + state matched):
- **Flagged Review Leads:** `1,185` (`31.9%`) — `124` **High**, `1,039` **Medium**, `22` **Low** priority
- **Estimated Flagged Exposure (`$ at Stake` vs. Peer Median):** **`$154,033,664.84`**
- **Signals:** `121` IQR outliers (all confirmed by Isolation Forest), `298` Isolation Forest outliers, **`3` real severity inversions**, **`959` real chargemaster inflation cases (`≥ 6×`)**
- **Median `% of Medicare`:** **`111.5%`** (Average Total Payments vs. Average Medicare Payments)

---

## Quick Start

### 1. Backend Setup (FastAPI + SQLite)

```powershell
cd backend
python -m pip install -r requirements.txt
python scripts/fetch_cms_data.py    # Optional: downloads & loads real CMS CSVs into SQLite
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- Swagger UI: `http://127.0.0.1:8000/docs`
- Health check: `http://127.0.0.1:8000/api/health`
- First startup automatically creates/migrates `backend/data/medirate.db` and seeds reference/demo tables if empty.

### 2. Frontend Setup (React + Vite)

In a separate terminal:

```powershell
cd frontend
npm install
npm run dev
```

*(On Windows PowerShell if execution policy blocks `npm.ps1`, use `npm.cmd install` and `npm.cmd run dev`.)*

Open **`http://localhost:5173`**. Production build: `npm.cmd run build`.

---

## REST API Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/health` | Service health check and active dataset ID |
| `GET` | `/api/datasets` | List datasets with `data_source`, `schema_version`, and quality counts |
| `GET` | `/api/sample-data?dataset=ps2\|basic` | Download synthetic PS2 MS-DRG or basic CPT CSV |
| `POST` | `/api/load-ps2-sample` | Load & analyze synthetic 16-hospital PS2 MS-DRG demo |
| `POST` | `/api/load-sample` | Load & analyze legacy synthetic CPT demo |
| `POST` | `/api/load-real-cms` | Analyze real SQLite `cms_medicare_inpatient` records (filterable by `states`, `drg_codes`) |
| `POST` | `/api/upload` | Stream-upload `.csv` (tall or wide) or `.json` (array or nested CMS) MRF |
| `POST` | `/api/ingest-local` | Stream multi-GB local CSV/JSON MRF directly from disk with optional code filtering |
| `GET` | `/api/preview?view=processed\|ghost\|excluded\|raw` | Preview processed, ghost/mix-up, excluded/duplicate, or verbatim raw rows |
| `POST` | `/api/preprocess` | Normalize, convert `$/case`, detect ghost/mix-ups, join SQLite CMS refs |
| `GET` | `/api/benchmark` | Comparable-group & Medicare benchmarks (`peer_adjust`, `anonymize`) |
| `GET` | `/api/top-drgs` | Top MS-DRG rollup (`% Medicare`, claims, anomalies, inversions) |
| `GET` | `/api/ps2-charts` | **DRG Severity Ladder** & **Paid-vs-Negotiated Gap** chart series |
| `POST` | `/api/detect-anomalies` | Run IQR + IF + structural checks + `$ at Stake` + priority tiers (preserves dispositions) |
| `GET` | `/api/anomalies` | Filterable audit queue (`status`, `priority`, `disposition`, `hospital_name`, `procedure_code`, `anonymize`) |
| `PATCH` | `/api/anomalies/{id}/disposition` | Update auditor disposition & notes, append `audit_disposition_log` |
| `GET` | `/api/anomalies/{id}/history` | Chronological disposition change history for a lead |
| `GET` | `/api/cms-reference` | Query SQLite MS-DRG weights & hospital metadata |
| `GET` | `/api/cms/status` | Live SQLite CMS table counts, real vs. snapshot status & sync log |
| `POST` | `/api/cms/import-csv` | Upload & import real CMS CSV directly into SQLite |
| `POST` | `/api/cms/sync-url` | Pull a public CMS CSV URL into SQLite |
| `GET` | `/api/dashboard` | Dynamic KPIs, exposure totals, top DRGs & chart series (`anonymize`) |
| `GET` | `/api/report` | Downloadable anonymized PS2 CSV audit report (`priority`, `disposition`, `anomalies_only`) |

---

## Optional Environment Variables

Core functionality requires **no API keys** and works offline.

| Variable | Default | Purpose |
|----------|---------|---------|
| `MEDIRATE_DB_PATH` | `backend/data/medirate.db` | SQLite database file path |
| `MEDIRATE_MIN_COMPARABLE_RECORDS` | `4` | Minimum peer records for statistical comparison |
| `MEDIRATE_IQR_MULTIPLIER` | `1.5` | Multiplier for IQR upper/lower bounds |
| `MEDIRATE_ISO_CONTAMINATION` | `0.08` | Default Isolation Forest contamination |
| `MEDIRATE_MEDICARE_BASE_RATE` | `6624.0` | National IPPS operating base rate approximation ($) |
| `MEDIRATE_MEDICARE_LABOR_SHARE` | `0.683` | IPPS labor share for wage-index adjustment |
| `MEDIRATE_GHOST_LOW` | `1.0` | Sentinel low ghost-rate threshold ($) |
| `MEDIRATE_GHOST_HIGH` | `999999.0` | Sentinel high ghost-rate threshold ($) |
| `MEDIRATE_CHARGE_INFLATION_RATIO` | `6.0` | Gross-charge / normalized-case-rate inflation threshold |
| `MEDIRATE_MAX_UPLOAD_BYTES` | `262144000` | Browser upload cap (250 MB; use `/api/ingest-local` for multi-GB) |
| `MEDIRATE_CSV_CHUNK_SIZE` | `10000` | Rows per streaming CSV chunk |
| `MEDIRATE_LLM_ENABLED` | `false` | Enable optional LLM explanation adapter |
| `MEDIRATE_LLM_PROVIDER` | `""` | Provider identifier for optional adapter |
| `MEDIRATE_LLM_MODEL` | `""` | Model identifier for optional adapter |
| `MEDIRATE_LLM_API_KEY` | `""` | API key for optional LLM explanation adapter |

---

## Testing

```powershell
cd backend
pytest -v
```

*(Install `pytest` if not already present via `python -m pip install pytest`.)*

---

## AI-Use Disclosure (Hackathon Guideline)

- **Anomaly Detection, Exposure & Benchmarking:** Performed strictly by deterministic statistics (**IQR**, **severity-inversion**, **ghost-rate**, **charge-ratio**, **exposure**, and **priority-tier rules**) and classical ML (**Scikit-learn `IsolationForest`**). **No LLM is used** for anomaly detection, benchmarking, or exposure math.
- **Explanations & Hypotheses:** Generated by a deterministic evidence engine (`DeterministicExplanationProvider`) citing computed thresholds and limitations; an optional LLM adapter interface exists but is **disabled by default**.
- **Development Assistance:** AI coding assistance (Antigravity / Gemini) was used to scaffold, refactor, test, and document the repository. All real public datasets and synthetic demo datasets are explicitly labelled and separated, with zero PHI or licensed AMA CPT descriptions.

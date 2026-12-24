# MediRate AI

**Inpatient MS-DRG Payment Anomaly Detection & Benchmarking Platform**
*Payment Integrity Hackathon — Problem Statement 2 (PS2): Payment Anomalies in Hospital MRFs, Focused on Top DRGs*

MediRate AI streams real multi-GB Hospital Machine-Readable Files (MRFs) in CSV and JSON, enforces a zero-silent-drop quarantine gate, normalizes heterogeneous payment methods (`case_rate`, `per_diem × GMLOS`, `percent_of_charges × gross_charge`, `estimated_allowed`) onto a comparable **`$/case`** basis, benchmarks against **Medicare IPPS** and wage/peer-adjusted hospitals, flags statistical/ML/structural anomalies, and explains every lead with plain-English rationale and step-by-step math traces.

> **Responsible Presentation Guardrail:** Flagged rows are **investigation leads for review**, **not** proven overpayments or fraud. Real hospital names and CCNs are masked (`HOSP_001`–`HOSP_020`) across every public DuckDB view (`v_public_*`), the Next.js web app, generated reports, and CSV exports. **Do not show the unmasked manifest table in [docs/SELECTION_RATIONALE.md](docs/SELECTION_RATIONALE.md) during public presentations.**

---

## Repository Architecture (Two Stacks)

This repository houses **two runnable applications**:

| Stack | Directory | Purpose | Default Data |
|---|---|---|---|
| **1. Primary PS2 Pipeline & Web App** *(recommended for judging)* | `config/`, `src/`, `web/`, `reports/`, `tests/` | Real-data **DuckDB + Polars + `ijson` + Parquet** pipeline powering the **Next.js 15** audit console (Postgres or bundled anonymized snapshot) and optional **Streamlit** dashboard | **Real public CMS FY2025 + real public hospital MRFs (anonymized)** in `web/src/data/public_snapshot.json` |
| **2. Interactive Upload & SQLite Workbench** *(optional)* | `backend/`, `frontend/` | **FastAPI + SQLite + React 18/Vite** app for uploading arbitrary CSV/JSON MRFs, streaming local multi-GB files, importing CMS CSVs, and tracking auditor dispositions | Auto-seeds **synthetic demo data** (`sample_ps2_drg_mrf.csv`) on first launch; real CMS CSVs can be imported in the UI |

> Note: `web/` is standalone and reads from PostgreSQL (`DATABASE_URL`) or `web/src/data/public_snapshot.json`; it does **not** connect to `backend/`.

---

## Key Verified Metrics & Transparent Coverage Disclosures

From the active anonymized public dataset (`Real CMS FY2025 IPPS/Impact/Inpatient + Real Public Hospital MRFs`):

- **CMS Reference Cohort:** `20` curated CA/TX acute-care hospitals (`11` CA, `9` TX) across `academic_teaching` (`7`), `large_nonprofit` (`4`), `for_profit` (`5`), and `rural_community` (`4`).
- **End-to-End Parsed MRFs:** **`6` full hospital MRFs** (`3` `cms_v3_2026_json` + `3` `cms_v2_tall_csv`) out of `20` curated manifest hospitals (`8` manifest rows carry verified direct URLs; `12` are blank/index-deferred slots pending URL resolution or deferred due to multi-GB size / WAF limits).
- **Exact Two-Stage Row Reconciliation (Zero Silent Drops):**
  - Raw DRG rows ingested (`raw_mrf_drg`): **`98,956`**
  - Stage 1 — Quality Validation Gate (`clean_mrf_drg`): **`98,928`** passed (`99.97%`), **`28`** rejected (ghost rates, APR-DRG mix-ups, missing fields)
  - Stage 2 — `$/Case` Normalization Gate (`fact_drg_rates_normalized`): **`73,827`** normalized (`74.6%`), **`25,101`** unconvertible quarantined (e.g., `algorithm`/`other` or `% of charges` without gross charge)
  - Total quarantined (`mrf_quarantine`, Stage 1 + Stage 2): **`25,129`** (`73,827 + 25,129 = 98,956` raw)
- **Observed Normalization Mix:** `CASE_RATE`: `69,008` · `PER_DIEM_X_GMLOS`: `3,853` · `PCT_OF_CHARGES`: `966`
- **Anomalies Flagged:** **`487`** leads (`15` High severity) · Median Commercial `% of Medicare`: **`130.6%`**
- **2026 Actual Allowed-Amount Coverage:** **`0` populated real rows** in the parsed public snapshot (`median_allowed_2026`, `p10`, `p90`, `claim_count` are blank or `count=0` in the 6 sampled source files). The schema, `/drg-explorer`, `/sandbox`, and `/inspector` fully support 2026 allowed-amount analysis.
- **Offline Snapshot Sampling:** When `DATABASE_URL` is unset, `web/src/data/public_snapshot.json` serves a prioritized subset of **`4,000` representative benchmarks** (out of **`73,827`** full normalized DuckDB rows) plus **all `487` anomalies**.

---

## Quick Start

### Option A — Primary Next.js Web App (`web/`, recommended)

Works immediately with zero database setup using the bundled anonymized real-data snapshot (`web/src/data/public_snapshot.json`):

```powershell
cd web
npm install
npm run dev
```

*(If PowerShell execution policy blocks `npm.ps1`, use `npm.cmd`.)*

Open **`http://localhost:3000`**:
- `/` — Executive Overview (Top DRGs, anomaly signal donut, CA/TX hospital multiple heatmap)
- `/anomalies` — Flagged Leads (math dossiers, hospital/DRG/severity filters, auditor triage)
- `/drg-explorer` — Severity & 2026 Reality (peer swarm, severity-family ladders, paid-vs-contracted gaps)
- `/sandbox` — What-If Sandbox (interactive LOS, CCR, and wage-index sliders)
- `/quality` — Data Quality & Traps (exact two-stage row reconciliation, method mix, cohort coverage)
- `/inspector` — Live MRF Inspector (in-browser CSV/JSON quarantine & normalization demo)

For persistent Postgres-backed deployment to Vercel + Neon/Supabase, see [DEPLOY_VERCEL.md](DEPLOY_VERCEL.md).

### Option B — Python Data Pipeline & Streamlit Dashboard (`src/`)

```powershell
python -m pip install -r requirements.txt
pytest tests/ -v
```

Run the DuckDB pipeline / regenerate reports and offline snapshot (after placing raw MRFs in `data/raw_mrfs/`):

```powershell
python -m src.db.schema
python -m src.acquisition.generate_rationale
python -m src.dashboard.generate_presentation
python -m src.db.export_snapshot
streamlit run src/dashboard/app.py
```

To push strictly anonymized `v_public_*` tables to PostgreSQL:

```powershell
$env:DATABASE_URL = "postgresql://user:password@host/db?sslmode=require"
python -m src.db.sync_to_postgres
```

### Option C — FastAPI + React/Vite Upload Workbench (`backend/` + `frontend/`)

```powershell
# Terminal 1: FastAPI backend (auto-seeds SQLite with synthetic sample_ps2_drg_mrf.csv)
cd backend
python -m pip install -r requirements.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# Terminal 2: React/Vite frontend (proxies /api -> 127.0.0.1:8000)
cd frontend
npm install
npm run dev
```

- Frontend UI: **`http://localhost:5173`**
- Backend Swagger UI: **`http://127.0.0.1:8000/docs`**
- To load real CMS data in this workbench, import official CSVs via the **CMS Database** page or run `python backend/scripts/fetch_cms_data.py` *(note: its fallback mirror pulls an older FY2011 Medicare inpatient archive; upload the latest FY2022–FY2025 CSV from `data.cms.gov` directly for current years)*.

---

## Project Layout

```
IITM-HACKATHON/
├── config/
│   ├── settings.py                        # Target DRGs, ghost thresholds, IPPS & ML config
│   └── hospitals_manifest.csv             # 20 curated CA/TX hospitals (internal acquisition manifest)
├── data/
│   └── cms_reference/                     # Bundled public CMS FY2025 IPPS/Impact/Inpatient CSVs
├── docs/
│   ├── SELECTION_RATIONALE.md             # Cohort rationale + manifest coverage disclosure
│   └── NORMALIZATION_ASSUMPTIONS.md       # $/case formulas, fallbacks, sensitivity bounds, limitations
├── reports/
│   ├── PRESENTATION_OUTLINE.md            # Anonymized presentation outline & exact row reconciliation
│   ├── investigation_leads.md             # Anonymized top-DRG & lead report
│   └── top_anomalies.csv                  # Anonymized top 50 anomalies export
├── src/
│   ├── acquisition/                       # Cohort curation, MRF downloads, CMS reference loaders
│   ├── ingestion/                         # Streaming ijson + Parquet & wide-CSV unpivoter
│   ├── quality/                           # Deterministic quarantine gate (ghost, APR-DRG, quantiles)
│   ├── normalization/                     # $/case converter & CCR cost estimation
│   ├── benchmarks/                        # Medicare IPPS + wage-adjusted hierarchical peer stats
│   ├── anomalies/                         # IQR/MAD-z, IsolationForest, severity inversions, explainer
│   ├── db/                                # DuckDB schema, v_public_* views, Postgres sync & snapshot export
│   └── dashboard/                         # Streamlit app, data access & report generators
├── web/                                   # Next.js 15 App Router audit console + API routes + snapshot
├── tests/                                 # 10 pytest modules covering schema, ingestion, quality, E2E
├── backend/                               # Optional FastAPI + SQLite live-upload workbench
├── frontend/                              # Optional React 18 + Vite UI for backend/
├── pyproject.toml                         # Root Python package & pytest config (medirate-drg-audit)
├── requirements.txt                       # Root pipeline dependencies (DuckDB, Polars, Streamlit, etc.)
└── DEPLOY_VERCEL.md                       # Vercel + Neon/Supabase deployment guide
```

---

## Key Documentation & Guardrails

- **Cohort & MS-DRG Selection:** [docs/SELECTION_RATIONALE.md](docs/SELECTION_RATIONALE.md)
- **Normalization Formulas & Limitations:** [docs/NORMALIZATION_ASSUMPTIONS.md](docs/NORMALIZATION_ASSUMPTIONS.md)
- **Presentation Outline & Exact Row Reconciliation:** [reports/PRESENTATION_OUTLINE.md](reports/PRESENTATION_OUTLINE.md)
- **Anonymized Investigation Leads:** [reports/investigation_leads.md](reports/investigation_leads.md)
- **Deployment Guide:** [DEPLOY_VERCEL.md](DEPLOY_VERCEL.md)

---

## AI-Use Disclosure (Hackathon Guideline)

- **Anomaly Detection, Normalization & Benchmarking (`src/` and `backend/`):** Executed strictly by deterministic formulas (IQR, MAD robust z-score, severity-inversion checks, ghost-rate and APR-DRG quarantine rules, charge-to-cost ratios, exposure math) and classical ML (`scikit-learn` `IsolationForest`). **No LLM is used** to detect anomalies, compute benchmarks, or calculate exposure.
- **Explanations & Root-Cause Hypotheses:** Generated by deterministic template/evidence engines citing computed statistics, formulas, and limitations (an optional LLM adapter interface exists in `backend/` and is **disabled by default**).
- **Development Assistance:** AI coding assistance (Antigravity / Gemini) was used to scaffold, refactor, audit, test, and document code across both the `src/`/`web/` and `backend/`/`frontend/` stacks. All metrics, test outputs, and public-data disclosures are verified directly against repository artifacts, with zero PHI or licensed AMA CPT descriptions included.

# Deploying MediRate AI (`web/`) to Vercel + Cloud Postgres

This guide walks through provisioning a free **Neon** (or **Supabase**) Postgres database, syncing anonymized inpatient MS-DRG analytics from local DuckDB, and deploying `web/` to **Vercel** with zero real hospital names or CCNs exposed.

---

## 1. Provision a Free Neon Postgres Database

### Option A — Direct on Neon Console
1. Sign in to [neon.tech](https://neon.tech) and create a new project (choose **US East (`aws-us-east-1`)** to match `web/vercel.json`'s `"regions": ["iad1"]` pinning for lowest DB latency).
2. Open **Connection Details** and copy the **Pooled connection string** (`-pooler` hostname with `?sslmode=require`), for example:
   ```text
   postgresql://neondb_owner:<password>@ep-example-pooler.us-east-1.aws.neon.tech/neondb?sslmode=require
   ```

### Option B — Via Vercel Marketplace Integration
1. In the Vercel Dashboard, open **Integrations → Browse Marketplace → Neon** and add a Neon database to your project.
2. Vercel automatically injects `DATABASE_URL` into your project's Environment Variables (copy that pooled `DATABASE_URL` into your local shell for Step 2).

---

## 2. Sync Anonymized Analytics from DuckDB to Postgres

Never commit `.env`, `.env.local`, `data/raw_mrfs/`, `*.duckdb`, or CCN-to-name lookup tables. Keep all raw ingestion and anonymization local inside DuckDB, then push only the curated `v_public_*` outputs to Postgres:

```powershell
# Ensure local Python environment is installed
python -m pip install -r requirements.txt

# Set your Neon/Supabase pooled Postgres URL in the current shell only
$env:DATABASE_URL = "postgresql://user:password@ep-example-pooler.us-east-1.aws.neon.tech/neondb?sslmode=require"

# Run the idempotent DuckDB -> Postgres sync
python -m src.db.sync_to_postgres
```

This creates and populates `hospitals_anon`, `drg_catalog`, `drg_benchmarks`, `anomalies`, `quality_scorecard`, and indexes (`(ms_drg, peer_group)`, `(hospital_anon_id, ms_drg)`, `(severity_score DESC)`), while seeding/preserving `auditor_reviews`.

---

## 3. Deploy `web/` to Vercel

1. Push your repository to GitHub (verify `git status` shows no `.env.local`, `*.duckdb`, or `data/raw_mrfs/` files tracked).
2. In **Vercel → Add New Project**, import your repository.
3. Under **Build & Development Settings**:
   - **Root Directory:** `web`
   - **Framework Preset:** `Next.js`
   - **Install Command:** `npm install`
   - **Build Command:** `npm run build`
4. Under **Environment Variables**, add:
   - `DATABASE_URL` = your pooled Neon/Supabase PostgreSQL connection string (`?sslmode=require`).
5. Click **Deploy**. (`web/vercel.json` pins serverless functions to `iad1` with `maxDuration: 30`.)

---

## 4. Post-Deployment Verification Checklist

Replace `<your-app>` with your deployed Vercel domain (`https://<your-app>.vercel.app`):

1. **Health & Row Counts (`GET /api/health`):**
   ```powershell
   Invoke-RestMethod "https://<your-app>.vercel.app/api/health"
   ```
   Confirm `"status": "ok"`, `"database": "connected"`, and non-zero counts for `hospitals_anon`, `drg_catalog`, `drg_benchmarks`, `anomalies`, `quality_scorecard`, and `auditor_reviews`.

2. **In-Browser MRF Mini-Inspector (`/inspector`):**
   - Open `https://<your-app>.vercel.app/inspector`.
   - Load **Tall CMS CSV (Ghost Rates + APR-DRG 383-4 + Mixed Methods)** or upload a `< 5 MB` test CSV/JSON and confirm ghost rates (`$0.01`, `9999999`, `1000000`) and `APR-DRG 383-4` are quarantined while valid rows convert to `$/case`.

3. **Live Triage Persistence (`/anomalies` + `PATCH /api/reviews/[anomalyId]`):**
   - Open `https://<your-app>.vercel.app/anomalies`, click any lead to open the **Audit Dossier** drawer, set status to **Confirmed Lead**, enter an auditor note, and click **Save to Postgres**.
   - Hard-refresh the browser (`Ctrl+Shift+R`) and verify the updated disposition and note persist from Postgres.
   - Re-running `python -m src.db.sync_to_postgres` later will refresh analytics without wiping any saved `auditor_reviews`.

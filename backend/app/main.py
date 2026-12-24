"""MediRate AI — FastAPI application entrypoint (PS2 Top-DRG Edition)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import router as api_router
from app.models.database import db_session, init_db
from app.services.anomaly_service import detect_anomalies
from app.services.cms_db_service import seed_cms_reference_tables_if_empty
from app.services.ingestion_service import ingest_from_path
from app.services.preprocessing_service import preprocess_dataset
from app.utils.config import SAMPLE_CSV_PATH, SAMPLE_PS2_CSV_PATH


def seed_sample_if_empty() -> None:
    """Ensure SQLite CMS reference tables exist and seed demo dataset only if DB is empty."""
    seed_cms_reference_tables_if_empty()
    with db_session() as conn:
        count = int(conn.execute("SELECT COUNT(*) AS cnt FROM datasets").fetchone()["cnt"])
    if count > 0:
        return

    target = SAMPLE_PS2_CSV_PATH if SAMPLE_PS2_CSV_PATH.exists() else SAMPLE_CSV_PATH
    if not target.exists():
        return

    upload_res = ingest_from_path(
        file_path=target,
        filename=target.name,
        is_synthetic=True,
        notes="Built-in synthetic PS2 Top-DRG demonstration dataset seeded automatically on first launch.",
    )
    ds_id = upload_res["dataset_id"]
    preprocess_dataset(dataset_id=ds_id)
    detect_anomalies(dataset_id=ds_id)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    init_db()
    seed_sample_if_empty()
    yield


app = FastAPI(
    title="MediRate AI API",
    description=(
        "Intelligent Healthcare Payment Anomaly Detection and Benchmarking Platform "
        "(Problem Statement 2: Payment Anomalies in Hospital MRFs, Focused on Top DRGs). "
        "Supports streaming CSV/JSON ingestion, $/case normalization across payment methods, "
        "2026 actual allowed-amount fields, Medicare IPPS & peer-adjusted benchmarking, "
        "IQR + Isolation Forest + severity-inversion / ghost-rate / APR-DRG mix-up detection, "
        "root-cause hypotheses, and hospital anonymization."
    ),
    version="2.0.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "*",
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def global_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=500, content={"detail": f"Internal server error: {str(exc)}"})


app.include_router(api_router)


@app.get("/", tags=["Root"])
def root() -> dict:
    return {
        "service": "MediRate AI",
        "version": "2.0.0",
        "tagline": "PS2 — Payment Anomalies in Hospital MRFs, Focused on Top DRGs",
        "docs": "/docs",
        "health": "/api/health",
    }

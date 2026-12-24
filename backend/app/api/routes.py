"""REST API routes for MediRate AI (PS2 MS-DRG + general MRF analytics)."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, StreamingResponse

from app.models.database import db_session, parse_json_field, resolve_dataset_id
from app.schemas.models import (
    DatasetSummary,
    DetectAnomaliesRequest,
    DetectAnomaliesResponse,
    DispositionUpdateRequest,
    HealthResponse,
    IngestLocalRequest,
    PreprocessRequest,
    PreprocessResponse,
    UploadResponse,
)
from app.services.anomaly_service import (
    AnomalyDetectionError,
    detect_anomalies,
    get_disposition_history,
    list_anomalies,
    update_anomaly_disposition,
)
from app.services.ps2_charts_service import get_ps2_chart_data
from app.services.benchmark_service import BenchmarkError, get_benchmarks, get_top_drg_summary
from app.services.cms_db_service import (
    export_medicare_inpatient_to_temp_csv,
    get_cms_db_status,
    import_drg_weights_csv,
    import_hospital_info_csv,
    import_medicare_inpatient_csv,
    sync_cms_from_url,
)
from app.services.cms_reference_service import get_all_reference_tables
from app.services.dashboard_service import get_dashboard_metrics
from app.services.ingestion_service import IngestionError, ingest_from_path
from app.services.preprocessing_service import PreprocessingError, preprocess_dataset
from app.services.report_service import ReportError, generate_audit_csv
from app.utils.config import (
    ALLOWED_EXTENSIONS,
    LLM_ENABLED,
    MAX_UPLOAD_BYTES,
    SAMPLE_CSV_PATH,
    SAMPLE_PS2_CSV_PATH,
)

router = APIRouter(prefix="/api", tags=["MediRate AI"])


@router.get("/health", response_model=HealthResponse, summary="Health check")
def health_check() -> HealthResponse:
    with db_session() as conn:
        active_id = resolve_dataset_id(conn)
    return HealthResponse(
        status="ok",
        service="MediRate AI API",
        version="2.0.0",
        llm_enabled=LLM_ENABLED,
        active_dataset_id=active_id,
    )


@router.get("/cms-reference", summary="Get CMS IPPS DRG weights & hospital metadata reference tables")
def cms_reference() -> Dict[str, Any]:
    return get_all_reference_tables()


@router.get("/cms/status", summary="Get SQLite CMS reference table status & sync audit log")
def cms_status() -> Dict[str, Any]:
    return get_cms_db_status()


@router.post("/cms/import-csv", summary="Import real CMS CSV directly into SQLite reference tables")
async def cms_import_csv(
    table_name: str = Form(..., pattern="^(cms_drg_weights|cms_hospital_info|cms_medicare_inpatient)$"),
    file: UploadFile = File(...),
    data_year: str = Form(default="FY2025"),
    filter_states: Optional[str] = Form(default=None),
    filter_drgs: Optional[str] = Form(default=None),
) -> Dict[str, Any]:
    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".csv") as tmp:
            tmp_path = Path(tmp.name)
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                tmp.write(chunk)
        src_label = file.filename or "uploaded_cms.csv"
        if table_name == "cms_drg_weights":
            return import_drg_weights_csv(tmp_path, source_label=src_label, fiscal_year=data_year, is_reference_sample=False)
        if table_name == "cms_hospital_info":
            return import_hospital_info_csv(tmp_path, source_label=src_label, is_reference_sample=False)
        states_list = [s.strip() for s in filter_states.split(",") if s.strip()] if filter_states else None
        drgs_list = [d.strip() for d in filter_drgs.split(",") if d.strip()] if filter_drgs else None
        return import_medicare_inpatient_csv(
            tmp_path, source_label=src_label, data_year=data_year, filter_states=states_list, filter_drgs=drgs_list
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        if tmp_path and tmp_path.exists():
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


@router.post("/cms/sync-url", summary="Download and import a public CMS CSV URL into SQLite")
def cms_sync_url(payload: Dict[str, Any]) -> Dict[str, Any]:
    table_name = str(payload.get("table_name", ""))
    url = str(payload.get("url", "")).strip()
    data_year = str(payload.get("data_year", "FY2025"))
    if table_name not in {"cms_drg_weights", "cms_hospital_info", "cms_medicare_inpatient"}:
        raise HTTPException(status_code=400, detail="Invalid table_name.")
    if not url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="URL must start with http:// or https://")
    try:
        return sync_cms_from_url(table_name=table_name, url=url, data_year=data_year)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/load-real-cms", summary="Analyze REAL CMS Medicare Inpatient DB records as a dataset")
def load_real_cms_dataset(payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    body = payload or {}
    states = body.get("states") or None
    drg_codes = body.get("drg_codes") or None
    tmp_path: Optional[Path] = None
    try:
        tmp_path, row_count = export_medicare_inpatient_to_temp_csv(states=states, drg_codes=drg_codes)
        upload_res = ingest_from_path(
            file_path=tmp_path,
            filename="cms_medicare_inpatient_real.csv",
            is_synthetic=False,
            notes=f"REAL public CMS Medicare Inpatient Hospitals by Provider & Service records ({row_count} rows).",
        )
        ds_id = upload_res["dataset_id"]
        with db_session() as conn:
            conn.execute("UPDATE datasets SET data_source = 'cms_medicare_inpatient' WHERE id = ?", (ds_id,))
        prep_res = preprocess_dataset(dataset_id=ds_id)
        det_res = detect_anomalies(dataset_id=ds_id)
        return {
            "dataset_id": ds_id,
            "upload": upload_res,
            "preprocess": prep_res,
            "detection": det_res,
            "message": f"Loaded and analyzed {row_count} REAL CMS Medicare Inpatient hospital-DRG records from SQLite.",
        }
    except (ValueError, IngestionError, PreprocessingError, AnomalyDetectionError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        if tmp_path and tmp_path.exists():
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


@router.get("/datasets", response_model=List[DatasetSummary], summary="List uploaded datasets")
def list_datasets() -> List[DatasetSummary]:
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM datasets ORDER BY id DESC").fetchall()
    return [
        DatasetSummary(
            id=int(r["id"]),
            filename=r["filename"],
            file_type=r["file_type"],
            schema_version=r["schema_version"] or "generic",
            data_source=r["data_source"] if "data_source" in r.keys() and r["data_source"] else "uploaded_mrf",
            status=r["status"],
            is_synthetic=bool(r["is_synthetic"]),
            uploaded_at=r["uploaded_at"],
            preprocessed_at=r["preprocessed_at"],
            anomalies_detected_at=r["anomalies_detected_at"],
            raw_row_count=int(r["raw_row_count"]),
            valid_row_count=int(r["valid_row_count"]),
            duplicate_count=int(r["duplicate_count"]),
            excluded_count=int(r["excluded_count"]),
            ghost_rate_count=int(r["ghost_rate_count"] or 0),
            code_mixup_count=int(r["code_mixup_count"] or 0),
            methodology_converted_count=int(r["methodology_converted_count"] or 0),
            column_mapping=parse_json_field(r["column_mapping_json"], {}),
            unmapped_columns=parse_json_field(r["unmapped_columns_json"], []),
            notes=r["notes"],
        )
        for r in rows
    ]


@router.get("/sample-data", summary="Download synthetic sample MRF CSV")
def download_sample_data(dataset: str = Query(default="ps2", pattern="^(ps2|basic)$")) -> FileResponse:
    path = SAMPLE_PS2_CSV_PATH if (dataset == "ps2" and SAMPLE_PS2_CSV_PATH.exists()) else SAMPLE_CSV_PATH
    if not path.exists():
        raise HTTPException(status_code=404, detail="Sample dataset file not found.")
    fname = "medirate_ai_ps2_drg_sample.csv" if dataset == "ps2" else "medirate_ai_synthetic_sample_mrf.csv"
    return FileResponse(path=str(path), media_type="text/csv", filename=fname)


@router.post("/load-sample", summary="Load and analyze synthetic basic sample dataset")
def load_sample_dataset() -> Dict[str, Any]:
    if not SAMPLE_CSV_PATH.exists():
        raise HTTPException(status_code=404, detail="Sample dataset file not found.")
    upload_res = ingest_from_path(
        file_path=SAMPLE_CSV_PATH,
        filename="sample_mrf.csv",
        is_synthetic=True,
        notes="Built-in synthetic CPT demonstration dataset (not actual hospital charges).",
    )
    ds_id = upload_res["dataset_id"]
    prep_res = preprocess_dataset(dataset_id=ds_id)
    det_res = detect_anomalies(dataset_id=ds_id)
    return {
        "dataset_id": ds_id,
        "upload": upload_res,
        "preprocess": prep_res,
        "detection": det_res,
        "message": "Synthetic demonstration dataset uploaded, preprocessed, and analyzed successfully.",
    }


@router.post("/load-ps2-sample", summary="Load and analyze synthetic PS2 Top-DRG hospital MRF dataset")
def load_ps2_sample_dataset() -> Dict[str, Any]:
    if not SAMPLE_PS2_CSV_PATH.exists():
        raise HTTPException(status_code=404, detail="PS2 sample dataset file not found.")
    upload_res = ingest_from_path(
        file_path=SAMPLE_PS2_CSV_PATH,
        filename="sample_ps2_drg_mrf.csv",
        is_synthetic=True,
        notes="Synthetic PS2 demonstration dataset: 16 hospitals across CA & TX, top MS-DRGs (871/872, 469/470, 291-293, 064-066), mixed methodologies, 2026 allowed fields, ghost rates, APR-DRG mix-up, and severity inversions.",
    )
    ds_id = upload_res["dataset_id"]
    prep_res = preprocess_dataset(dataset_id=ds_id)
    det_res = detect_anomalies(dataset_id=ds_id)
    return {
        "dataset_id": ds_id,
        "upload": upload_res,
        "preprocess": prep_res,
        "detection": det_res,
        "message": "PS2 Top-DRG synthetic demo dataset ingested, normalized, and analyzed successfully.",
    }


@router.post("/upload", response_model=UploadResponse, summary="Stream-upload CSV or JSON MRF file")
async def upload_file(
    file: UploadFile = File(..., description="Hospital MRF file (.csv or .json)"),
    is_synthetic: bool = Form(default=False),
    notes: Optional[str] = Form(default=None),
    filter_codes: Optional[str] = Form(default=None, description="Optional comma-separated codes to retain"),
) -> UploadResponse:
    filename = file.filename or "upload.csv"
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file format '{ext or 'unknown'}'. Please upload a .csv or .json file.",
        )

    tmp_path: Optional[Path] = None
    try:
        # Stream upload to disk in 1 MB chunks so large files do not exhaust RAM
        total_bytes = 0
        with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
            tmp_path = Path(tmp.name)
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_UPLOAD_BYTES:
                    raise IngestionError(
                        f"File exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB browser upload cap. "
                        "Use POST /api/ingest-local to stream multi-GB files directly from disk."
                    )
                tmp.write(chunk)

        if total_bytes == 0:
            raise IngestionError("Uploaded file is empty.")

        codes_list = [c.strip() for c in filter_codes.split(",") if c.strip()] if filter_codes else None
        result = ingest_from_path(
            file_path=tmp_path,
            filename=filename,
            is_synthetic=is_synthetic,
            notes=notes,
            filter_codes=codes_list,
        )
        return UploadResponse(**result)
    except IngestionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Unexpected upload error: {exc}") from exc
    finally:
        if tmp_path and tmp_path.exists():
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


@router.post("/ingest-local", summary="Stream multi-GB local CSV/JSON MRF file directly from disk")
def ingest_local(payload: IngestLocalRequest) -> Dict[str, Any]:
    path = Path(payload.file_path).expanduser().resolve()
    try:
        upload_res = ingest_from_path(
            file_path=path,
            filename=path.name,
            is_synthetic=payload.is_synthetic,
            notes=payload.notes or f"Stream-ingested from local path: {path.name}",
            filter_codes=payload.filter_codes,
        )
        ds_id = upload_res["dataset_id"]
        if not payload.run_pipeline or upload_res["missing_required_fields"]:
            return {"dataset_id": ds_id, "upload": upload_res}

        prep_res = preprocess_dataset(dataset_id=ds_id)
        det_res = detect_anomalies(dataset_id=ds_id)
        return {
            "dataset_id": ds_id,
            "upload": upload_res,
            "preprocess": prep_res,
            "detection": det_res,
            "message": f"Stream-ingested and analyzed '{path.name}'.",
        }
    except (IngestionError, PreprocessingError, AnomalyDetectionError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/preview", summary="Preview uploaded records and data quality summary")
def preview_dataset(
    dataset_id: Optional[int] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    view: str = Query(default="processed", pattern="^(raw|processed|excluded|ghost)$"),
) -> Dict[str, Any]:
    with db_session() as conn:
        ds_id = resolve_dataset_id(conn, dataset_id)
        if ds_id is None:
            return {
                "dataset_id": None,
                "dataset": None,
                "view": view,
                "total_rows": 0,
                "rows": [],
                "quality_summary": {},
            }

        ds_row = conn.execute("SELECT * FROM datasets WHERE id = ?", (ds_id,)).fetchone()
        dataset_info = {
            "id": int(ds_row["id"]),
            "filename": ds_row["filename"],
            "file_type": ds_row["file_type"],
            "schema_version": ds_row["schema_version"] or "generic",
            "status": ds_row["status"],
            "is_synthetic": bool(ds_row["is_synthetic"]),
            "uploaded_at": ds_row["uploaded_at"],
            "raw_row_count": int(ds_row["raw_row_count"]),
            "valid_row_count": int(ds_row["valid_row_count"]),
            "duplicate_count": int(ds_row["duplicate_count"]),
            "excluded_count": int(ds_row["excluded_count"]),
            "ghost_rate_count": int(ds_row["ghost_rate_count"] or 0),
            "code_mixup_count": int(ds_row["code_mixup_count"] or 0),
            "methodology_converted_count": int(ds_row["methodology_converted_count"] or 0),
            "source_columns": parse_json_field(ds_row["source_columns_json"], []),
            "column_mapping": parse_json_field(ds_row["column_mapping_json"], {}),
            "unmapped_columns": parse_json_field(ds_row["unmapped_columns_json"], []),
        }
        quality_summary = parse_json_field(ds_row["quality_summary_json"], {})

        if view == "raw":
            total = int(conn.execute("SELECT COUNT(*) AS cnt FROM raw_records WHERE dataset_id = ?", (ds_id,)).fetchone()["cnt"])
            raw_rows = conn.execute(
                "SELECT row_index, raw_json FROM raw_records WHERE dataset_id = ? ORDER BY row_index ASC LIMIT ? OFFSET ?",
                (ds_id, limit, offset),
            ).fetchall()
            rows = [{"row_index": int(r["row_index"]), **json.loads(r["raw_json"])} for r in raw_rows]
        elif view == "excluded":
            total = int(conn.execute("SELECT COUNT(*) AS cnt FROM pricing_records WHERE dataset_id = ? AND is_valid = 0", (ds_id,)).fetchone()["cnt"])
            rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT id, hospital_name, procedure_code, code_type, procedure_name, payer_name,
                           raw_negotiated_value, methodology, billing_class, service_setting,
                           currency, is_duplicate, exclusion_reason
                    FROM pricing_records
                    WHERE dataset_id = ? AND is_valid = 0
                    ORDER BY id ASC LIMIT ? OFFSET ?
                    """,
                    (ds_id, limit, offset),
                ).fetchall()
            ]
            for r in rows:
                r["is_duplicate"] = bool(r["is_duplicate"])
        elif view == "ghost":
            total = int(
                conn.execute(
                    "SELECT COUNT(*) AS cnt FROM pricing_records WHERE dataset_id = ? AND (is_ghost_rate = 1 OR code_mixup_flag = 1)",
                    (ds_id,),
                ).fetchone()["cnt"]
            )
            rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT id, hospital_name, procedure_code, code_type, payer_name,
                           raw_negotiated_value, negotiated_rate, is_ghost_rate,
                           ghost_rate_reason, code_mixup_flag, exclusion_reason
                    FROM pricing_records
                    WHERE dataset_id = ? AND (is_ghost_rate = 1 OR code_mixup_flag = 1)
                    ORDER BY id ASC LIMIT ? OFFSET ?
                    """,
                    (ds_id, limit, offset),
                ).fetchall()
            ]
        else:
            total = int(conn.execute("SELECT COUNT(*) AS cnt FROM pricing_records WHERE dataset_id = ?", (ds_id,)).fetchone()["cnt"])
            if total == 0:
                raw_total = int(conn.execute("SELECT COUNT(*) AS cnt FROM raw_records WHERE dataset_id = ?", (ds_id,)).fetchone()["cnt"])
                raw_rows = conn.execute(
                    "SELECT row_index, raw_json FROM raw_records WHERE dataset_id = ? ORDER BY row_index ASC LIMIT ? OFFSET ?",
                    (ds_id, limit, offset),
                ).fetchall()
                return {
                    "dataset_id": ds_id,
                    "dataset": dataset_info,
                    "view": "raw",
                    "total_rows": raw_total,
                    "rows": [{"row_index": int(r["row_index"]), **json.loads(r["raw_json"])} for r in raw_rows],
                    "quality_summary": quality_summary,
                }
            rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT id, hospital_name, procedure_code, code_type, payer_name,
                           methodology, raw_negotiated_value, negotiated_rate, normalization_formula,
                           gross_charge, median_allowed_amount, claim_count,
                           medicare_expected_rate, pct_of_medicare,
                           is_ghost_rate, code_mixup_flag, is_valid, is_duplicate, exclusion_reason
                    FROM pricing_records
                    WHERE dataset_id = ?
                    ORDER BY is_valid DESC, is_ghost_rate DESC, id ASC LIMIT ? OFFSET ?
                    """,
                    (ds_id, limit, offset),
                ).fetchall()
            ]
            for r in rows:
                r["is_valid"] = bool(r["is_valid"])
                r["is_duplicate"] = bool(r["is_duplicate"])
                r["is_ghost_rate"] = bool(r["is_ghost_rate"])
                r["code_mixup_flag"] = bool(r["code_mixup_flag"])

    return {
        "dataset_id": ds_id,
        "dataset": dataset_info,
        "view": view,
        "total_rows": total,
        "rows": rows,
        "quality_summary": quality_summary,
    }


@router.post("/preprocess", response_model=PreprocessResponse, summary="Clean, normalize, convert $/case, and validate")
def run_preprocess(payload: Optional[PreprocessRequest] = None) -> PreprocessResponse:
    req = payload or PreprocessRequest()
    try:
        result = preprocess_dataset(dataset_id=req.dataset_id, user_mapping=req.column_mapping)
        return PreprocessResponse(**result)
    except PreprocessingError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Preprocessing failed: {exc}") from exc


@router.get("/benchmark", summary="Get comparable-group & Medicare benchmarks")
def benchmark_prices(
    dataset_id: Optional[int] = Query(default=None),
    procedure_code: Optional[str] = Query(default=None),
    payer_name: Optional[str] = Query(default=None),
    billing_class: Optional[str] = Query(default=None),
    service_setting: Optional[str] = Query(default=None),
    currency: Optional[str] = Query(default=None),
    hospital_name: Optional[str] = Query(default=None),
    comparable_only: bool = Query(default=False),
    peer_adjust: bool = Query(default=False),
    anonymize: bool = Query(default=False),
) -> Dict[str, Any]:
    try:
        return get_benchmarks(
            dataset_id=dataset_id,
            procedure_code=procedure_code,
            payer_name=payer_name,
            billing_class=billing_class,
            service_setting=service_setting,
            currency=currency,
            hospital_name=hospital_name,
            comparable_only=comparable_only,
            peer_adjust=peer_adjust,
            anonymize=anonymize,
        )
    except BenchmarkError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/top-drgs", summary="Get top MS-DRG rollup summary")
def top_drgs(
    dataset_id: Optional[int] = Query(default=None),
    anonymize: bool = Query(default=False),
) -> Dict[str, Any]:
    return get_top_drg_summary(dataset_id=dataset_id, anonymize=anonymize)


@router.get("/ps2-charts", summary="Get DRG Severity Ladder & 2026 Paid-vs-Negotiated Gap chart series")
def ps2_charts(
    dataset_id: Optional[int] = Query(default=None),
    drg_family: Optional[str] = Query(default=None),
    procedure_code: Optional[str] = Query(default=None),
    payer_name: Optional[str] = Query(default=None),
    anonymize: bool = Query(default=False),
) -> Dict[str, Any]:
    return get_ps2_chart_data(
        dataset_id=dataset_id,
        drg_family=drg_family,
        procedure_code=procedure_code,
        payer_name=payer_name,
        anonymize=anonymize,
    )


@router.post("/detect-anomalies", response_model=DetectAnomaliesResponse, summary="Run IQR, IF & PS2 structural checks")
def run_anomaly_detection(payload: Optional[DetectAnomaliesRequest] = None) -> DetectAnomaliesResponse:
    req = payload or DetectAnomaliesRequest()
    try:
        result = detect_anomalies(
            dataset_id=req.dataset_id,
            iqr_multiplier=req.iqr_multiplier,
            contamination=req.contamination,
            min_comparable_records=req.min_comparable_records,
            use_isolation_forest=req.use_isolation_forest,
            peer_adjust=req.peer_adjust,
        )
        return DetectAnomaliesResponse(**result)
    except (AnomalyDetectionError, BenchmarkError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Anomaly detection failed: {exc}") from exc


@router.get("/anomalies", summary="List detected anomalies with root-cause hypotheses & explanations")
def get_anomalies(
    dataset_id: Optional[int] = Query(default=None),
    hospital_name: Optional[str] = Query(default=None),
    procedure_code: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    algorithm: Optional[str] = Query(default=None),
    priority: Optional[str] = Query(default=None),
    disposition: Optional[str] = Query(default=None),
    anomalies_only: bool = Query(default=False),
    anonymize: bool = Query(default=False),
) -> Dict[str, Any]:
    return list_anomalies(
        dataset_id=dataset_id,
        hospital_name=hospital_name,
        procedure_code=procedure_code,
        status=status,
        algorithm=algorithm,
        priority=priority,
        disposition=disposition,
        anomalies_only=anomalies_only,
        anonymize=anonymize,
    )


@router.patch("/anomalies/{anomaly_id}/disposition", summary="Update auditor disposition & notes on a lead")
def patch_anomaly_disposition(anomaly_id: int, payload: DispositionUpdateRequest) -> Dict[str, Any]:
    try:
        return update_anomaly_disposition(
            anomaly_id=anomaly_id,
            disposition_status=payload.disposition_status,
            reviewer_name=payload.reviewer_name,
            reviewer_notes=payload.reviewer_notes,
        )
    except AnomalyDetectionError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/anomalies/{anomaly_id}/history", summary="Get disposition change audit history for a lead")
def anomaly_disposition_history(anomaly_id: int) -> List[Dict[str, Any]]:
    return get_disposition_history(anomaly_id)


@router.get("/dashboard", summary="Get dynamically computed dashboard metrics & top DRGs")
def get_dashboard(
    dataset_id: Optional[int] = Query(default=None),
    procedure_code: Optional[str] = Query(default=None),
    anonymize: bool = Query(default=False),
) -> Dict[str, Any]:
    return get_dashboard_metrics(
        dataset_id=dataset_id,
        procedure_code=procedure_code,
        anonymize=anonymize,
    )


@router.get("/report", summary="Download PS2 CSV audit report")
def download_report(
    dataset_id: Optional[int] = Query(default=None),
    anomalies_only: bool = Query(default=False),
    hospital_name: Optional[str] = Query(default=None),
    procedure_code: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    priority: Optional[str] = Query(default=None),
    disposition: Optional[str] = Query(default=None),
    anonymize: bool = Query(default=False),
) -> StreamingResponse:
    try:
        csv_text, filename = generate_audit_csv(
            dataset_id=dataset_id,
            anomalies_only=anomalies_only,
            hospital_name=hospital_name,
            procedure_code=procedure_code,
            status=status,
            priority=priority,
            disposition=disposition,
            anonymize=anonymize,
        )
    except ReportError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return StreamingResponse(
        iter([csv_text]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

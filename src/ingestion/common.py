"""Shared streaming helpers: DRG filtering, field normalization, RSS memory, and Parquet batching."""

from __future__ import annotations

import ctypes
import os
import re
import sys
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from src.ingestion.models import RateTypeLiteral, RawMRFRow, SettingLiteral

DRG_CODE_TYPE_PATTERN = re.compile(
    r"(?:^|[^A-Z0-9])(MS-?DRG|APR-?DRG|TRICARE-?DRG|DRG)(?:$|[^A-Z0-9])",
    re.IGNORECASE,
)
DRG_CODE_PREFIX_PATTERN = re.compile(r"^(?:MS-?DRG|APR-?DRG|DRG)[-:\s]*(\d{1,3})$", re.IGNORECASE)
DRG_DESC_KEYWORDS = (
    "W MCC",
    "W CC",
    "W/O CC/MCC",
    "W/O MCC",
    "WITHOUT CC/MCC",
    "SEPTICEMIA",
    "HEART FAILURE",
    "MAJOR HIP AND KNEE",
    "INTRACRANIAL HEMORRHAGE",
)

PARQUET_ARROW_SCHEMA = pa.schema(
    [
        pa.field("hospital_ccn", pa.string()),
        pa.field("source_file", pa.string()),
        pa.field("schema_layout", pa.string()),
        pa.field("billing_code", pa.string()),
        pa.field("billing_code_type", pa.string()),
        pa.field("description", pa.string()),
        pa.field("setting", pa.string()),
        pa.field("payer_name", pa.string()),
        pa.field("plan_name", pa.string()),
        pa.field("rate_type", pa.string()),
        pa.field("standard_charge_dollar", pa.float64()),
        pa.field("standard_charge_percentage", pa.float64()),
        pa.field("estimated_allowed_amount", pa.float64()),
        pa.field("median_allowed", pa.float64()),
        pa.field("p10_allowed", pa.float64()),
        pa.field("p90_allowed", pa.float64()),
        pa.field("claim_count", pa.int64()),
        pa.field("additional_notes", pa.string()),
        pa.field("hospital_name", pa.string()),
        pa.field("billing_class", pa.string()),
        pa.field("gross_charge", pa.float64()),
        pa.field("discounted_cash_price", pa.float64()),
        pa.field("methodology_raw", pa.string()),
        pa.field("effective_date", pa.string()),
    ]
)


def to_float(val: Any) -> float | None:
    """Parse numeric charge/percentage/allowed values safely."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    text = str(val).strip().replace("$", "").replace(",", "").replace("%", "")
    if text.lower() in {"", "nan", "none", "null", "n/a", "na", "not available", "*"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def to_int(val: Any) -> int | None:
    """Parse integer claim counts safely."""
    num = to_float(val)
    return int(round(num)) if num is not None else None


def normalize_setting(raw_setting: Any) -> SettingLiteral:
    """Normalize setting strings to 'inpatient', 'outpatient', or 'both'."""
    text = str(raw_setting or "").strip().lower()
    if not text:
        return "inpatient"
    if "both" in text or ("inpatient" in text and "outpatient" in text) or text in {"all", "ip/op"}:
        return "both"
    if "outpatient" in text or text in {"op", "ambulatory", "clinic"}:
        return "outpatient"
    return "inpatient"


def normalize_rate_type(
    raw_methodology: Any = None,
    *,
    has_dollar: bool = False,
    has_pct: bool = False,
    has_algorithm: bool = False,
    explicit_rate_type: RateTypeLiteral | None = None,
) -> RateTypeLiteral:
    """Map CMS methodology or metric name to canonical rate_type."""
    if explicit_rate_type is not None:
        return explicit_rate_type
    meth = str(raw_methodology or "").strip().lower()
    if meth in {"gross", "gross_charge"}:
        return "gross"
    if meth in {"cash", "discounted_cash", "discounted_cash_price", "self_pay"}:
        return "cash"
    if "per diem" in meth or "per_diem" in meth or "perdiem" in meth:
        return "per_diem"
    if "percent" in meth or "pct" in meth or (has_pct and not has_dollar):
        return "negotiated_pct"
    if "algorithm" in meth or has_algorithm:
        return "algorithm"
    if (
        has_dollar
        or "case" in meth
        or "drg" in meth
        or "fee" in meth
        or "fixed" in meth
        or "negotiated" in meth
        or "bundled" in meth
    ):
        return "negotiated_dollar"
    return "other"


def extract_drg_code(billing_code: Any, billing_code_type: Any = "") -> str:
    """Normalize a billing code string for DRG matching (zero-padded 3 digits when numeric)."""
    code_str = str(billing_code or "").strip()
    if not code_str:
        return ""
    pref = DRG_CODE_PREFIX_PATTERN.match(code_str)
    if pref:
        return pref.group(1).zfill(3)
    type_upper = str(billing_code_type or "").upper()
    if DRG_CODE_TYPE_PATTERN.search(type_upper):
        digits = re.sub(r"[^0-9]", "", code_str)
        if digits and len(digits) <= 3:
            return digits.zfill(3)
    return code_str


def is_drg_record(
    billing_code_type: Any,
    billing_code: Any,
    description: Any = "",
    setting: Any = "",
) -> bool:
    """Return True if a row represents a DRG (MS-DRG, APR-DRG, or inpatient DRG) item."""
    code_str = str(billing_code or "").strip()
    if not code_str:
        return False
    type_str = str(billing_code_type or "").strip()
    if type_str:
        return bool(DRG_CODE_TYPE_PATTERN.search(type_str))

    if DRG_CODE_PREFIX_PATTERN.match(code_str):
        return True

    # Fallback when code_type is missing: strict 3-digit numeric DRG range (001-999) + inpatient/DRG cues
    if re.fullmatch(r"\d{3}", code_str):
        desc_upper = str(description or "").upper()
        setting_lower = str(setting or "").lower()
        if "inpatient" in setting_lower or any(kw in desc_upper for kw in DRG_DESC_KEYWORDS):
            return True
    return False


def get_peak_rss_mb() -> float:
    """Return process peak RSS memory in MiB (Windows & POSIX)."""
    if sys.platform == "win32":
        try:
            class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_ulong),
                    ("PageFaultCount", ctypes.c_ulong),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = _PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            if ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                return round(counters.PeakWorkingSetSize / (1024 * 1024), 2)
        except Exception:
            return 0.0
    else:
        try:
            import resource

            usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            # macOS reports bytes, Linux reports KiB
            divisor = 1024 * 1024 if sys.platform == "darwin" else 1024
            return round(usage / divisor, 2)
        except Exception:
            return 0.0
    return 0.0


class ParquetBatchWriter:
    """Accumulates RawMRFRow records up to batch_size and flushes compressed Parquet files."""

    def __init__(
        self,
        staging_dir: Path,
        file_prefix: str,
        batch_size: int = 10_000,
    ) -> None:
        self.staging_dir = Path(staging_dir)
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        safe_prefix = re.sub(r"[^A-Za-z0-9_.-]+", "_", file_prefix).strip("_") or "mrf"
        self.file_prefix = safe_prefix
        self.batch_size = max(1, batch_size)
        self._buffer: list[dict[str, Any]] = []
        self._part_index = 0
        self.written_files: list[Path] = []
        self.total_rows_written = 0

    def add(self, row: RawMRFRow) -> None:
        self._buffer.append(row.model_dump())
        if len(self._buffer) >= self.batch_size:
            self.flush()

    def add_many(self, rows: list[RawMRFRow]) -> None:
        for row in rows:
            self.add(row)

    def flush(self) -> Path | None:
        if not self._buffer:
            return None
        out_path = self.staging_dir / f"{self.file_prefix}_part_{self._part_index:04d}.parquet"
        table = pa.Table.from_pylist(self._buffer, schema=PARQUET_ARROW_SCHEMA)
        pq.write_table(table, out_path, compression="zstd")
        self.written_files.append(out_path)
        self.total_rows_written += len(self._buffer)
        self._part_index += 1
        self._buffer.clear()
        return out_path

    def close(self) -> list[Path]:
        self.flush()
        return list(self.written_files)

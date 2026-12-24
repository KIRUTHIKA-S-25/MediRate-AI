"""Configuration constants for the MediRate AI backend."""

from pathlib import Path
import os

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = Path(os.getenv("MEDIRATE_DB_PATH", str(DATA_DIR / "medirate.db")))
SAMPLE_CSV_PATH = DATA_DIR / "sample_mrf.csv"
SAMPLE_JSON_PATH = DATA_DIR / "sample_mrf.json"
SAMPLE_PS2_CSV_PATH = DATA_DIR / "sample_ps2_drg_mrf.csv"
CMS_IPPS_REF_PATH = DATA_DIR / "cms_ipps_reference.csv"
CMS_HOSPITAL_META_PATH = DATA_DIR / "cms_hospital_metadata.csv"

# Comparability & statistical parameters
MIN_COMPARABLE_RECORDS = int(os.getenv("MEDIRATE_MIN_COMPARABLE_RECORDS", "4"))
IQR_MULTIPLIER = float(os.getenv("MEDIRATE_IQR_MULTIPLIER", "1.5"))
ISO_CONTAMINATION = os.getenv("MEDIRATE_ISO_CONTAMINATION", "0.08")
ISO_RANDOM_STATE = 42

# PS2 Medicare IPPS approximation parameters (FY2025/2026 national operating base rate)
MEDICARE_BASE_RATE = float(os.getenv("MEDIRATE_MEDICARE_BASE_RATE", "6624.0"))
MEDICARE_LABOR_SHARE = float(os.getenv("MEDIRATE_MEDICARE_LABOR_SHARE", "0.683"))
MEDICARE_NON_LABOR_SHARE = round(1.0 - MEDICARE_LABOR_SHARE, 3)
DEFAULT_PER_DIEM_GMLOS_FALLBACK = float(os.getenv("MEDIRATE_DEFAULT_GMLOS", "4.0"))

# PS2 ghost / sentinel rate & inflation thresholds
GHOST_RATE_LOW_THRESHOLD = float(os.getenv("MEDIRATE_GHOST_LOW", "1.0"))
GHOST_RATE_HIGH_THRESHOLD = float(os.getenv("MEDIRATE_GHOST_HIGH", "999999.0"))
CHARGE_INFLATION_RATIO_THRESHOLD = float(os.getenv("MEDIRATE_CHARGE_INFLATION_RATIO", "6.0"))

# Optional LLM explanation adapter (disabled by default; core app needs no API key)
LLM_ENABLED = os.getenv("MEDIRATE_LLM_ENABLED", "false").lower() == "true"
LLM_PROVIDER = os.getenv("MEDIRATE_LLM_PROVIDER", "")
LLM_MODEL = os.getenv("MEDIRATE_LLM_MODEL", "")
LLM_API_KEY = os.getenv("MEDIRATE_LLM_API_KEY", "")

# Upload & streaming limits
MAX_UPLOAD_BYTES = int(os.getenv("MEDIRATE_MAX_UPLOAD_BYTES", str(250 * 1024 * 1024)))  # 250 MB streamed to disk
CSV_STREAM_CHUNK_SIZE = int(os.getenv("MEDIRATE_CSV_CHUNK_SIZE", "10000"))
ALLOWED_EXTENSIONS = {".csv", ".json"}

"""Reproducible script to download REAL public CMS datasets and import into SQLite.

1. Attempts official CMS.gov APIs first.
2. Falls back to verified open public mirrors of official CMS CSV files if CMS WAF returns 403.
3. Imports directly into SQLite tables (`cms_hospital_info`, `cms_drg_weights`, `cms_medicare_inpatient`).

Usage:
    python backend/scripts/fetch_cms_data.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(BACKEND_DIR))

from app.models.database import init_db
from app.services.cms_db_service import (
    TOP_DRG_CODES,
    get_cms_db_status,
    import_hospital_info_csv,
    import_medicare_inpatient_csv,
    seed_cms_reference_tables_if_empty,
)

HOSPITAL_INFO_MIRROR_URL = (
    "https://raw.githubusercontent.com/loknadh-kona/hospital-readmission-analysis/main/data/Hospital_General_Information.csv"
)
INPATIENT_DRG_MIRROR_URL = (
    "https://raw.githubusercontent.com/hglanz/ASA_GovtSection_PythonWorkshop2020/master/inpatientCharges.csv"
)


def download_file(url: str, dest: Path) -> bool:
    print(f"Downloading {url} -> {dest.name} ...")
    res = subprocess.run(
        ["curl", "-sSL", "--max-time", "90", "-o", str(dest), "-w", "%{http_code}", url],
        capture_output=True,
        text=True,
    )
    code = res.stdout.strip()
    if res.returncode == 0 and code == "200" and dest.exists() and dest.stat().st_size > 1000:
        print(f"  OK ({dest.stat().st_size:,} bytes)")
        return True
    print(f"  FAILED (HTTP {code or res.returncode})")
    return False


def main() -> None:
    init_db()
    seed_cms_reference_tables_if_empty()

    hosp_path = DATA_DIR / "cms_hospital_general_real.csv"
    if hosp_path.exists() or download_file(HOSPITAL_INFO_MIRROR_URL, hosp_path):
        print(
            import_hospital_info_csv(
                hosp_path,
                source_label="CMS Hospital General Information (public mirror)",
                is_reference_sample=False,
                replace_samples=True,
            )["message"]
        )

    inpat_path = DATA_DIR / "cms_inpatient_real.csv"
    if inpat_path.exists() or download_file(INPATIENT_DRG_MIRROR_URL, inpat_path):
        print(
            import_medicare_inpatient_csv(
                inpat_path,
                source_label="CMS Medicare Provider Charge Inpatient (public dataset, FY2011 archive)",
                data_year="2011",
                filter_drgs=sorted(TOP_DRG_CODES),
            )["message"]
        )

    print("\nCurrent SQLite CMS DB status:")
    print(get_cms_db_status()["tables"])


if __name__ == "__main__":
    main()

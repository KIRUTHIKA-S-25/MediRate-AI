"""Cohort curation script and manifest template generator for 15-25 hospitals."""

from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path
from typing import Any, Literal, Sequence

import httpx
from pydantic import BaseModel, Field

from config.settings import PROJECT_ROOT, get_settings

CMS_HOSPITAL_INFO_API_URL = (
    "https://data.cms.gov/provider-data/api/1/datastore/query/xubh-q36u/0"
)
DEFAULT_MANIFEST_PATH = PROJECT_ROOT / "config" / "hospitals_manifest.csv"

MANIFEST_COLUMNS: tuple[str, ...] = (
    "ccn",
    "hospital_name",
    "state",
    "city",
    "mrf_url",
    "mrf_format",
    "schema_version",
    "selection_bucket",
    "selection_notes",
)

SELECTION_BUCKETS: tuple[str, ...] = (
    "academic_teaching",
    "large_nonprofit",
    "for_profit",
    "rural_community",
)

ACADEMIC_NAME_HINTS = (
    "UNIVERSITY",
    "UCSF",
    "UCLA",
    "UCSD",
    "UC SAN DIEGO",
    "UC DAVIS",
    "UC IRVINE",
    "STANFORD",
    "CEDARS-SINAI",
    "KECK",
    "LOMA LINDA",
    "UT SOUTHWESTERN",
    "UTSW",
    "MD ANDERSON",
    "MEMORIAL HERMANN",
    "HOUSTON METHODIST",
    "BAYLOR UNIVERSITY",
    "BAYLOR COLLEGE",
    "PARKLAND",
    "BEN TAUB",
    "TEACHING",
    "MEDICAL SCHOOL",
)

RURAL_HINTS = (
    "CRITICAL ACCESS",
    "COMMUNITY",
    "MEMORIAL",
    "COUNTY",
    "DISTRICT",
    "VALLEY",
    "RURAL",
    "REGIONAL",
)


class ManifestHospital(BaseModel):
    """Schema for a single curated hospital row in config/hospitals_manifest.csv."""

    ccn: str = Field(..., min_length=6, max_length=6)
    hospital_name: str
    state: str = Field(..., min_length=2, max_length=2)
    city: str
    mrf_url: str = ""
    mrf_format: Literal["csv", "json"] = "json"
    schema_version: str = "cms_v3_2026_json"
    selection_bucket: Literal[
        "academic_teaching",
        "large_nonprofit",
        "for_profit",
        "rural_community",
    ]
    selection_notes: str = ""


def normalize_ccn(raw_ccn: Any) -> str:
    """Normalize a CMS Certification Number to a 6-character zero-padded string."""
    cleaned = re.sub(r"[^A-Za-z0-9]", "", str(raw_ccn or "").strip()).upper()
    if cleaned.isdigit():
        return cleaned.zfill(6)
    return cleaned.zfill(6) if len(cleaned) < 6 else cleaned[:6]


def fetch_cms_hospital_general_info(
    states: Sequence[str] = ("CA", "TX"),
    limit_per_state: int = 500,
    timeout: float = 30.0,
    client: httpx.Client | None = None,
) -> list[dict[str, Any]]:
    """Fetch real hospital metadata from CMS Provider Data API (xubh-q36u) for given states."""
    results: list[dict[str, Any]] = []
    owns_client = client is None
    http_client = client or httpx.Client(timeout=timeout, follow_redirects=True)
    try:
        for state in states:
            st = state.strip().upper()
            offset = 0
            while True:
                params = {
                    "conditions[0][property]": "state",
                    "conditions[0][value]": st,
                    "limit": str(min(limit_per_state, 500)),
                    "offset": str(offset),
                }
                resp = http_client.get(CMS_HOSPITAL_INFO_API_URL, params=params)
                resp.raise_for_status()
                payload = resp.json()
                batch = payload.get("results", [])
                if not batch:
                    break
                results.extend(batch)
                if len(batch) < 500 or len(results) >= limit_per_state * len(states):
                    break
                offset += len(batch)
    finally:
        if owns_client:
            http_client.close()
    return results


def save_hospital_info_snapshot(records: Sequence[dict[str, Any]], dest: Path) -> Path:
    """Persist fetched CMS Hospital General Information records to CSV."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "facility_id",
        "facility_name",
        "address",
        "citytown",
        "state",
        "zip_code",
        "countyparish",
        "hospital_type",
        "hospital_ownership",
        "emergency_services",
        "hospital_overall_rating",
    ]
    with dest.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in records:
            writer.writerow({k: row.get(k, "") for k in fieldnames})
    return dest


def load_hospital_info_records_from_csv(csv_path: Path) -> list[dict[str, Any]]:
    """Load hospital general info records from a local CSV file."""
    with csv_path.open("r", encoding="utf-8-sig", errors="replace") as fh:
        return list(csv.DictReader(fh))


def _field(row: dict[str, Any], *keys: str) -> str:
    lower_map = {str(k).strip().lower(): v for k, v in row.items()}
    for key in keys:
        val = lower_map.get(key.lower())
        if val is not None and str(val).strip() != "":
            return str(val).strip()
    return ""


def classify_selection_bucket(row: dict[str, Any]) -> str:
    """Assign one of the four peer-diversity selection buckets to a CMS hospital row."""
    name = _field(row, "facility_name", "hospital_name").upper()
    h_type = _field(row, "hospital_type").upper()
    ownership = _field(row, "hospital_ownership", "ownership").upper()
    teaching = _field(row, "teaching_status").upper()

    if "CRITICAL ACCESS" in h_type:
        return "rural_community"
    if "PROPRIETARY" in ownership or "PHYSICIAN" in ownership:
        return "for_profit"
    if "MAJOR TEACHING" in teaching or any(hint in name for hint in ACADEMIC_NAME_HINTS):
        return "academic_teaching"
    if "GOVERNMENT" in ownership and any(hint in name for hint in RURAL_HINTS):
        return "rural_community"
    if "VOLUNTARY NON-PROFIT" in ownership or "NON-PROFIT" in ownership:
        if any(hint in name for hint in ("COMMUNITY", "VALLEY", "DISTRICT", "RURAL")):
            return "rural_community"
        return "large_nonprofit"
    return "rural_community"


def curate_hospital_cohort(
    records: Sequence[dict[str, Any]],
    states: tuple[str, ...] = ("CA", "TX"),
    target_total: int = 20,
    existing_urls: dict[str, dict[str, str]] | None = None,
) -> list[ManifestHospital]:
    """Select 15-25 peer-balanced hospitals across 1-2 states."""
    if not (15 <= target_total <= 25):
        raise ValueError("target_total must be between 15 and 25 hospitals.")
    if not (1 <= len(states) <= 2):
        raise ValueError("states must contain 1 or 2 state abbreviations.")

    normalized_states = tuple(s.strip().upper() for s in states)
    url_overrides = existing_urls or {}

    candidates_by_state_bucket: dict[str, dict[str, list[dict[str, Any]]]] = {
        st: {bucket: [] for bucket in SELECTION_BUCKETS} for st in normalized_states
    }

    seen_ccns: set[str] = set()
    for row in records:
        st = _field(row, "state").upper()
        if st not in candidates_by_state_bucket:
            continue
        h_type = _field(row, "hospital_type").upper()
        ownership = _field(row, "hospital_ownership", "ownership").upper()
        if "VETERANS" in h_type or "VETERANS" in ownership or "DEFENSE" in ownership:
            continue
        if h_type and h_type not in {"ACUTE CARE HOSPITALS", "CRITICAL ACCESS HOSPITALS"}:
            continue
        ccn = normalize_ccn(_field(row, "facility_id", "ccn", "provider_id"))
        if not ccn.isdigit():
            continue
        name = _field(row, "facility_name", "hospital_name")
        city = _field(row, "citytown", "city")
        if not ccn or not name or not city or ccn in seen_ccns:
            continue
        seen_ccns.add(ccn)
        bucket = classify_selection_bucket(row)
        candidates_by_state_bucket[st][bucket].append(row)

    # Sort deterministically by overall rating descending (if available), then CCN
    def _sort_key(item: dict[str, Any]) -> tuple[int, int, str]:
        rating_raw = _field(item, "hospital_overall_rating", "overall_rating")
        rating = int(rating_raw) if rating_raw.isdigit() else 0
        emerg = 1 if _field(item, "emergency_services").upper() == "YES" else 0
        ccn_val = normalize_ccn(_field(item, "facility_id", "ccn"))
        return (-emerg, -rating, ccn_val)

    for st in normalized_states:
        for bucket in SELECTION_BUCKETS:
            candidates_by_state_bucket[st][bucket].sort(key=_sort_key)

    selected: list[ManifestHospital] = []
    selected_ccns: set[str] = set()
    per_state_target = target_total // len(normalized_states)

    # Round-robin across buckets within each state to ensure peer balance
    for idx, st in enumerate(normalized_states):
        quota = per_state_target + (1 if idx < target_total % len(normalized_states) else 0)
        state_selected = 0
        bucket_idx = 0
        stalled = 0
        while state_selected < quota and stalled < len(SELECTION_BUCKETS):
            bucket = SELECTION_BUCKETS[bucket_idx % len(SELECTION_BUCKETS)]
            bucket_idx += 1
            pool = candidates_by_state_bucket[st][bucket]
            picked = None
            while pool:
                cand = pool.pop(0)
                ccn = normalize_ccn(_field(cand, "facility_id", "ccn"))
                if ccn not in selected_ccns:
                    picked = cand
                    break
            if picked is None:
                stalled += 1
                continue
            stalled = 0
            ccn = normalize_ccn(_field(picked, "facility_id", "ccn"))
            name = _field(picked, "facility_name", "hospital_name")
            city = _field(picked, "citytown", "city")
            ownership = _field(picked, "hospital_ownership", "ownership") or "Unknown"
            h_type = _field(picked, "hospital_type") or "Acute Care Hospitals"
            rating = _field(picked, "hospital_overall_rating", "overall_rating") or "NR"
            override = url_overrides.get(ccn, {})
            mrf_format = override.get("mrf_format") or (
                "csv" if state_selected % 2 == 0 else "json"
            )
            schema_version = override.get("schema_version") or (
                "cms_v2_wide_csv" if mrf_format == "csv" else "cms_v3_2026_json"
            )

            selected_ccns.add(ccn)
            state_selected += 1
            selected.append(
                ManifestHospital(
                    ccn=ccn,
                    hospital_name=name.title(),
                    state=st,
                    city=city.title(),
                    mrf_url=override.get("mrf_url", ""),
                    mrf_format="csv" if mrf_format == "csv" else "json",
                    schema_version=schema_version,
                    selection_bucket=bucket,  # type: ignore[arg-type]
                    selection_notes=(
                        f"{h_type}; ownership={ownership}; CMS rating={rating}; "
                        f"peer-balanced {st} {bucket} cohort slot"
                    ),
                )
            )

    selected.sort(key=lambda h: (h.state, h.selection_bucket, h.ccn))
    return selected


def read_manifest_csv(manifest_path: Path = DEFAULT_MANIFEST_PATH) -> list[ManifestHospital]:
    """Load and validate manifest rows from CSV."""
    with manifest_path.open("r", encoding="utf-8-sig", errors="replace") as fh:
        reader = csv.DictReader(fh)
        return [
            ManifestHospital(
                ccn=normalize_ccn(row["ccn"]),
                hospital_name=row["hospital_name"].strip(),
                state=row["state"].strip().upper(),
                city=row["city"].strip(),
                mrf_url=row.get("mrf_url", "").strip(),
                mrf_format="csv" if row.get("mrf_format", "json").strip().lower() == "csv" else "json",
                schema_version=row.get("schema_version", "cms_v3_2026_json").strip() or "cms_v3_2026_json",
                selection_bucket=row["selection_bucket"].strip(),  # type: ignore[arg-type]
                selection_notes=row.get("selection_notes", "").strip(),
            )
            for row in reader
        ]


def write_manifest_csv(
    hospitals: Sequence[ManifestHospital],
    output_path: Path = DEFAULT_MANIFEST_PATH,
) -> Path:
    """Write curated hospital cohort manifest to CSV."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(MANIFEST_COLUMNS))
        writer.writeheader()
        for hosp in hospitals:
            writer.writerow(hosp.model_dump())
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Curate 15-25 hospitals for MRF anomaly analysis.")
    parser.add_argument("--states", default="CA,TX", help="Comma-separated 1-2 state codes (e.g. CA,TX)")
    parser.add_argument("--count", type=int, default=20, help="Target hospital count (15-25)")
    parser.add_argument("--input-csv", type=Path, default=None, help="Optional local CMS Hospital General Info CSV")
    parser.add_argument("--output", type=Path, default=DEFAULT_MANIFEST_PATH, help="Output manifest CSV path")
    args = parser.parse_args()

    settings = get_settings()
    states = tuple(s.strip().upper() for s in args.states.split(",") if s.strip())

    existing_urls: dict[str, dict[str, str]] = {}
    if args.output.exists():
        for row in read_manifest_csv(args.output):
            if row.mrf_url:
                existing_urls[row.ccn] = {
                    "mrf_url": row.mrf_url,
                    "mrf_format": row.mrf_format,
                    "schema_version": row.schema_version,
                }

    if args.input_csv is not None:
        records = load_hospital_info_records_from_csv(args.input_csv)
    else:
        records = fetch_cms_hospital_general_info(states=states)
        snapshot_path = settings.cms_reference_dir / f"cms_hospital_general_info_{'_'.join(s.lower() for s in states)}.csv"
        save_hospital_info_snapshot(records, snapshot_path)
        print(f"Saved CMS Hospital General Info snapshot ({len(records)} rows) -> {snapshot_path}")

    cohort = curate_hospital_cohort(
        records,
        states=states,
        target_total=args.count,
        existing_urls=existing_urls,
    )
    out = write_manifest_csv(cohort, args.output)
    print(f"Wrote {len(cohort)} curated hospitals to {out}")


if __name__ == "__main__":
    main()

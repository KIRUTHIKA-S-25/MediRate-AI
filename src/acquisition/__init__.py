"""MRF and CMS dataset acquisition utilities."""

from typing import Any

__all__ = [
    "DEFAULT_MANIFEST_PATH",
    "DownloadResult",
    "ManifestHospital",
    "compute_sha256",
    "curate_hospital_cohort",
    "derive_severity_tier",
    "download_from_manifest",
    "fetch_cms_hospital_general_info",
    "generate_selection_rationale",
    "load_hcris_and_impact",
    "load_hospital_general_info",
    "load_ipps_table5",
    "load_manifest_cohort_seed",
    "load_medicare_provider_drg",
    "normalize_ccn",
    "read_manifest_csv",
    "stream_download_file",
    "write_manifest_csv",
]

_EXPORT_MAP = {
    "DEFAULT_MANIFEST_PATH": "src.acquisition.curate_cohort",
    "ManifestHospital": "src.acquisition.curate_cohort",
    "curate_hospital_cohort": "src.acquisition.curate_cohort",
    "fetch_cms_hospital_general_info": "src.acquisition.curate_cohort",
    "normalize_ccn": "src.acquisition.curate_cohort",
    "read_manifest_csv": "src.acquisition.curate_cohort",
    "write_manifest_csv": "src.acquisition.curate_cohort",
    "DownloadResult": "src.acquisition.download_mrfs",
    "compute_sha256": "src.acquisition.download_mrfs",
    "download_from_manifest": "src.acquisition.download_mrfs",
    "stream_download_file": "src.acquisition.download_mrfs",
    "generate_selection_rationale": "src.acquisition.generate_rationale",
    "derive_severity_tier": "src.acquisition.load_cms_reference",
    "load_hcris_and_impact": "src.acquisition.load_cms_reference",
    "load_hospital_general_info": "src.acquisition.load_cms_reference",
    "load_ipps_table5": "src.acquisition.load_cms_reference",
    "load_manifest_cohort_seed": "src.acquisition.load_cms_reference",
    "load_medicare_provider_drg": "src.acquisition.load_cms_reference",
}


def __getattr__(name: str) -> Any:
    mod_name = _EXPORT_MAP.get(name)
    if mod_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod = __import__(mod_name, fromlist=[name])
    return getattr(mod, name)

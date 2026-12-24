"""Streaming HTTP MRF downloader with resume, retry, Content-Length logging, and SHA-256."""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import time
from pathlib import Path
from typing import Literal, Sequence

import httpx
from pydantic import BaseModel

from config.settings import get_settings
from src.acquisition.curate_cohort import (
    DEFAULT_MANIFEST_PATH,
    ManifestHospital,
    read_manifest_csv,
)

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
ACCESS_BLOCKED_STATUS_CODES = {401, 403, 407}


class DownloadResult(BaseModel):
    """Outcome metadata for a single MRF download attempt."""

    ccn: str
    hospital_name: str
    url: str
    destination: str
    status: Literal[
        "downloaded",
        "resumed",
        "already_exists",
        "skipped_no_url",
        "blocked",
        "failed",
    ]
    bytes_downloaded: int = 0
    content_length: int | None = None
    sha256: str | None = None
    http_status: int | None = None
    error: str | None = None


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")
    return slug[:40] or "hospital"


def compute_sha256(file_path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Compute SHA-256 hex digest for a local file via streaming reads."""
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_total_from_content_range(header_val: str | None) -> int | None:
    if not header_val:
        return None
    match = re.search(r"/(\d+)$", header_val.strip())
    return int(match.group(1)) if match else None


def stream_download_file(
    url: str,
    dest_path: Path,
    *,
    ccn: str = "",
    hospital_name: str = "",
    timeout_seconds: float | None = None,
    max_retries: int = 3,
    backoff_seconds: float = 1.0,
    chunk_size: int = 65_536,
    overwrite: bool = False,
    client: httpx.Client | None = None,
) -> DownloadResult:
    """Stream an MRF URL to disk with resume (.part), retries, Content-Length logging, and SHA-256."""
    settings = get_settings()
    timeout = timeout_seconds if timeout_seconds is not None else settings.http_timeout_seconds
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_path.with_name(dest_path.name + ".part")

    if dest_path.exists() and not overwrite:
        sha = compute_sha256(dest_path)
        size = dest_path.stat().st_size
        logger.info("Skipping existing file %s (%d bytes, sha256=%s)", dest_path.name, size, sha)
        return DownloadResult(
            ccn=ccn,
            hospital_name=hospital_name,
            url=url,
            destination=str(dest_path),
            status="already_exists",
            bytes_downloaded=size,
            content_length=size,
            sha256=sha,
        )

    owns_client = client is None
    http_client = client or httpx.Client(timeout=timeout, follow_redirects=True)
    try:
        last_error: str | None = None
        last_status: int | None = None

        for attempt in range(1, max_retries + 1):
            existing_bytes = part_path.stat().st_size if part_path.exists() and not overwrite else 0
            headers = {"Range": f"bytes={existing_bytes}-"} if existing_bytes > 0 else {}

            try:
                with http_client.stream("GET", url, headers=headers) as resp:
                    last_status = resp.status_code

                    if resp.status_code in ACCESS_BLOCKED_STATUS_CODES:
                        msg = f"Access blocked by remote server (HTTP {resp.status_code})"
                        logger.warning("%s for %s", msg, url)
                        return DownloadResult(
                            ccn=ccn,
                            hospital_name=hospital_name,
                            url=url,
                            destination=str(dest_path),
                            status="blocked",
                            http_status=resp.status_code,
                            error=msg,
                        )

                    if resp.status_code == 416 and existing_bytes > 0:
                        part_path.replace(dest_path)
                        sha = compute_sha256(dest_path)
                        size = dest_path.stat().st_size
                        return DownloadResult(
                            ccn=ccn,
                            hospital_name=hospital_name,
                            url=url,
                            destination=str(dest_path),
                            status="resumed",
                            bytes_downloaded=size,
                            content_length=size,
                            sha256=sha,
                            http_status=resp.status_code,
                        )

                    if resp.status_code in RETRYABLE_STATUS_CODES:
                        last_error = f"HTTP {resp.status_code}"
                        logger.warning(
                            "Attempt %d/%d failed for %s (%s)",
                            attempt,
                            max_retries,
                            url,
                            last_error,
                        )
                        if attempt < max_retries:
                            time.sleep(backoff_seconds * (2 ** (attempt - 1)))
                            continue
                        break

                    resp.raise_for_status()

                    is_resumed = resp.status_code == 206 and existing_bytes > 0
                    mode = "ab" if is_resumed else "wb"
                    if not is_resumed and existing_bytes > 0:
                        existing_bytes = 0

                    raw_len = resp.headers.get("Content-Length")
                    content_length = int(raw_len) if raw_len and raw_len.isdigit() else None
                    total_expected = (
                        _parse_total_from_content_range(resp.headers.get("Content-Range"))
                        or (existing_bytes + content_length if content_length is not None else None)
                    )
                    logger.info(
                        "Downloading %s -> %s (resume=%s, offset=%d, content_length=%s, total_expected=%s)",
                        url,
                        dest_path.name,
                        is_resumed,
                        existing_bytes,
                        content_length,
                        total_expected,
                    )

                    written = 0
                    with part_path.open(mode) as out_fh:
                        for chunk in resp.iter_bytes(chunk_size=chunk_size):
                            if chunk:
                                out_fh.write(chunk)
                                written += len(chunk)

                    part_path.replace(dest_path)
                    final_size = dest_path.stat().st_size
                    sha = compute_sha256(dest_path)
                    logger.info(
                        "Completed %s: %d bytes on disk (sha256=%s)",
                        dest_path.name,
                        final_size,
                        sha,
                    )
                    return DownloadResult(
                        ccn=ccn,
                        hospital_name=hospital_name,
                        url=url,
                        destination=str(dest_path),
                        status="resumed" if is_resumed else "downloaded",
                        bytes_downloaded=written,
                        content_length=total_expected if total_expected is not None else final_size,
                        sha256=sha,
                        http_status=resp.status_code,
                    )

            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = str(exc)
                logger.warning(
                    "Attempt %d/%d transport/timeout error for %s: %s",
                    attempt,
                    max_retries,
                    url,
                    last_error,
                )
                if attempt < max_retries:
                    time.sleep(backoff_seconds * (2 ** (attempt - 1)))
                    continue
            except httpx.HTTPStatusError as exc:
                last_status = exc.response.status_code
                last_error = f"HTTP {exc.response.status_code}"
                logger.error("Non-retryable HTTP error for %s: %s", url, last_error)
                break

        return DownloadResult(
            ccn=ccn,
            hospital_name=hospital_name,
            url=url,
            destination=str(dest_path),
            status="failed",
            http_status=last_status,
            error=last_error or "Unknown download failure",
        )
    finally:
        if owns_client:
            http_client.close()


def download_from_manifest(
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    output_dir: Path | None = None,
    *,
    timeout_seconds: float | None = None,
    max_retries: int = 3,
    overwrite: bool = False,
    receipt_path: Path | None = None,
    client: httpx.Client | None = None,
) -> list[DownloadResult]:
    """Download all populated MRF URLs in config/hospitals_manifest.csv."""
    settings = get_settings()
    target_dir = output_dir or settings.raw_mrfs_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    hospitals: Sequence[ManifestHospital] = read_manifest_csv(manifest_path)

    results: list[DownloadResult] = []
    for hosp in hospitals:
        dest = target_dir / f"{hosp.ccn}_{_slugify(hosp.hospital_name)}.{hosp.mrf_format}"
        if not hosp.mrf_url or not hosp.mrf_url.lower().startswith(("http://", "https://")):
            logger.info("Skipping %s (%s): no populated MRF URL", hosp.ccn, hosp.hospital_name)
            results.append(
                DownloadResult(
                    ccn=hosp.ccn,
                    hospital_name=hosp.hospital_name,
                    url=hosp.mrf_url,
                    destination=str(dest),
                    status="skipped_no_url",
                )
            )
            continue

        result = stream_download_file(
            hosp.mrf_url,
            dest,
            ccn=hosp.ccn,
            hospital_name=hosp.hospital_name,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            overwrite=overwrite,
            client=client,
        )
        results.append(result)

    receipt_file = receipt_path or (target_dir / "download_receipts.json")
    receipt_file.write_text(
        json.dumps([r.model_dump() for r in results], indent=2),
        encoding="utf-8",
    )
    return results


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Stream-download hospital MRFs from manifest.")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    results = download_from_manifest(
        manifest_path=args.manifest,
        output_dir=args.output_dir,
        timeout_seconds=args.timeout,
        max_retries=args.retries,
        overwrite=args.overwrite,
    )
    counts: dict[str, int] = {}
    for res in results:
        counts[res.status] = counts.get(res.status, 0) + 1
    print(f"MRF download summary: {counts}")


if __name__ == "__main__":
    main()

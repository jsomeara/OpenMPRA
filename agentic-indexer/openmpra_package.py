"""Validation and handoff of source-preserving OpenMPRA study packages."""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
from pathlib import Path
from typing import Any

from openmpra_config import (
    DB_ROOT,
    DEFAULT_MAX_PACKAGE_BYTES,
    DEFAULT_MAX_PACKAGE_FILES,
    DEFAULT_MAX_SINGLE_FILE_BYTES,
    OPENMPRA_ID_RE,
    PACKAGE_ALLOWED_FIELDS,
    PACKAGE_REQUIRED_FIELDS,
    PACKAGE_STUDY_FOCUSES,
    PROJECT_ROOT,
)
from openmpra_utils import (
    format_bytes,
    normalize_work_id,
    normalized_doi,
    same_publication,
    valid_iso_date,
    valid_iso_timestamp,
)


_DB_HANDOFF_LOCK = threading.Lock()


def validate_study_package(
    package_dir: Path,
    openmpra_id: str,
    candidate_openalex_id: str,
    max_package_bytes: int = DEFAULT_MAX_PACKAGE_BYTES,
    max_single_file_bytes: int = DEFAULT_MAX_SINGLE_FILE_BYTES,
    max_package_files: int = DEFAULT_MAX_PACKAGE_FILES,
) -> list[str]:
    """Validate the package contract and per-package storage limits."""

    errors: list[str] = []
    if package_dir.is_symlink():
        return ["study package directory must not be a symlink"]
    if not package_dir.is_dir():
        return [f"missing study package directory: {package_dir}"]
    if package_dir.name != openmpra_id:
        errors.append("study package directory name does not match its supplied ID")

    expected_root_entries = {"metadata.json", "full_text.txt", "raw_data"}
    try:
        actual_root_entries = {entry.name for entry in package_dir.iterdir()}
    except OSError as exc:
        return [f"could not inspect study package directory: {exc}"]
    unexpected_root_entries = sorted(actual_root_entries - expected_root_entries)
    missing_root_entries = sorted(expected_root_entries - actual_root_entries)
    if unexpected_root_entries:
        errors.append(
            "unexpected files at package root: " + ", ".join(unexpected_root_entries)
        )
    if missing_root_entries:
        errors.append("missing package entries: " + ", ".join(missing_root_entries))

    metadata: dict[str, Any] | None = None
    metadata_path = package_dir / "metadata.json"
    if metadata_path.is_symlink() or not metadata_path.is_file():
        errors.append("metadata.json is missing or is not a regular file")
    else:
        try:
            parsed_metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            errors.append(f"metadata.json is not valid UTF-8 JSON: {exc}")
        else:
            if not isinstance(parsed_metadata, dict):
                errors.append("metadata.json must contain a JSON object")
            else:
                metadata = parsed_metadata

    if metadata is not None:
        missing_fields = [
            field for field in PACKAGE_REQUIRED_FIELDS if field not in metadata
        ]
        unknown_fields = sorted(set(metadata) - PACKAGE_ALLOWED_FIELDS)
        if missing_fields:
            errors.append("metadata.json is missing: " + ", ".join(missing_fields))
        if unknown_fields:
            errors.append(
                "metadata.json contains fields outside FORMAT.md: "
                + ", ".join(unknown_fields)
            )

        if metadata.get("openmpra_id") != openmpra_id:
            errors.append("metadata.json.openmpra_id does not match the supplied ID")
        if not isinstance(metadata.get("format_version"), str) or not metadata.get(
            "format_version", ""
        ).strip():
            errors.append("metadata.json.format_version must be a non-empty string")
        for field in ("name", "description", "comments"):
            if not isinstance(metadata.get(field), str):
                errors.append(f"metadata.json.{field} must be a string")

        authors = metadata.get("authors")
        if not isinstance(authors, list) or not authors:
            errors.append("metadata.json.authors must be a non-empty array")
        elif any(
            not (
                isinstance(author, str)
                and author.strip()
                or isinstance(author, dict)
                and isinstance(author.get("name"), str)
                and author["name"].strip()
            )
            for author in authors
        ):
            errors.append("metadata.json.authors contains an invalid author")

        links = metadata.get("links")
        if not isinstance(links, list) or not links:
            errors.append("metadata.json.links must be a non-empty array of URLs")
        elif any(not isinstance(link, str) or not link.strip() for link in links):
            errors.append("metadata.json.links must contain only non-empty strings")

        openalex_ids = metadata.get("openalex_ids")
        if not isinstance(openalex_ids, list) or not openalex_ids:
            errors.append("metadata.json.openalex_ids must be a non-empty array")
        else:
            invalid_ids = [
                str(value)
                for value in openalex_ids
                if not isinstance(value, str) or not re.fullmatch(r"W\d+", value)
            ]
            if invalid_ids:
                errors.append(
                    "metadata.json.openalex_ids must use bare W... IDs: "
                    + ", ".join(invalid_ids)
                )
            candidate_id = normalize_work_id(candidate_openalex_id)
            if candidate_id not in openalex_ids:
                errors.append(
                    "metadata.json.openalex_ids does not include the candidate OpenAlex ID"
                )

        if not valid_iso_date(metadata.get("study_date")):
            errors.append("metadata.json.study_date must be a valid YYYY-MM-DD date")
        if metadata.get("study_focus") not in PACKAGE_STUDY_FOCUSES:
            errors.append(
                "metadata.json.study_focus must be variant_focused or "
                "region_or_section_focused"
            )
        if not valid_iso_timestamp(metadata.get("last_updated")):
            errors.append(
                "metadata.json.last_updated must be an ISO-8601 timestamp with a timezone"
            )

    full_text_path = package_dir / "full_text.txt"
    if full_text_path.is_symlink() or not full_text_path.is_file():
        errors.append("full_text.txt is missing or is not a regular file")
    else:
        try:
            full_text = full_text_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            errors.append(f"full_text.txt is not valid UTF-8 text: {exc}")
        else:
            if not full_text.strip():
                errors.append("full_text.txt is empty")
            if "\x00" in full_text:
                errors.append("full_text.txt contains binary NUL bytes")

    raw_data_path = package_dir / "raw_data"
    package_files: list[Path] = []
    for root, directories, filenames in os.walk(package_dir, followlinks=False):
        root_path = Path(root)
        for directory in directories:
            path = root_path / directory
            if path.is_symlink():
                errors.append(
                    f"package contains a symlink: {path.relative_to(package_dir)}"
                )
        for filename in filenames:
            path = root_path / filename
            if path.is_symlink():
                errors.append(
                    f"package contains a symlink: {path.relative_to(package_dir)}"
                )
            elif path.is_file():
                package_files.append(path)

    if raw_data_path.is_symlink() or not raw_data_path.is_dir():
        errors.append("raw_data is missing or is not a directory")
    else:
        raw_files = [path for path in package_files if raw_data_path in path.parents]
        if not raw_files:
            errors.append("raw_data contains no source artifact")

    if len(package_files) > max_package_files:
        errors.append(
            f"package contains {len(package_files)} files, exceeding the limit of "
            f"{max_package_files}"
        )
    total_bytes = 0
    for path in package_files:
        try:
            size = path.stat().st_size
        except OSError as exc:
            errors.append(
                f"could not stat package file {path.relative_to(package_dir)}: {exc}"
            )
            continue
        total_bytes += size
        if size > max_single_file_bytes:
            errors.append(
                f"{path.relative_to(package_dir)} is {format_bytes(size)}, exceeding the "
                f"single-file limit of {format_bytes(max_single_file_bytes)}; omit "
                "redundant raw sequencing when processed MPRA results are available"
            )
    if total_bytes > max_package_bytes:
        errors.append(
            f"package is {format_bytes(total_bytes)}, exceeding the package limit of "
            f"{format_bytes(max_package_bytes)}; retain source-native processed MPRA "
            "result tables and do not include redundant raw sequencing"
        )

    return errors


def handoff_study_package(
    agent_dir: Path,
    work: dict[str, Any],
    max_package_bytes: int = DEFAULT_MAX_PACKAGE_BYTES,
    max_single_file_bytes: int = DEFAULT_MAX_SINGLE_FILE_BYTES,
    max_package_files: int = DEFAULT_MAX_PACKAGE_FILES,
) -> tuple[Path | None, list[str]]:
    """Validate and move one positive package into the project database."""

    openmpra_id = str(work.get("openmpra_id") or "")
    package_dir = agent_dir / openmpra_id
    errors = validate_study_package(
        package_dir,
        openmpra_id,
        normalize_work_id(work.get("openalex_id")),
        max_package_bytes=max_package_bytes,
        max_single_file_bytes=max_single_file_bytes,
        max_package_files=max_package_files,
    )
    if errors:
        return None, errors

    # A lock keeps simultaneous package moves from racing on the destination
    # directory. There is deliberately no aggregate database-size check.
    with _DB_HANDOFF_LOCK:
        try:
            DB_ROOT.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return None, [f"could not create database directory {DB_ROOT}: {exc}"]
        if DB_ROOT.is_symlink() or not DB_ROOT.is_dir():
            return None, [f"database path is not a normal directory: {DB_ROOT}"]

        candidate_ids = {normalize_work_id(work.get("openalex_id"))}
        candidate_ids.update(
            normalize_work_id(value) for value in work.get("merged_openalex_ids") or []
        )
        candidate_ids.discard("")
        for existing in database_study_records():
            existing_ids = {normalize_work_id(existing.get("openalex_id"))}
            existing_ids.update(
                normalize_work_id(value)
                for value in existing.get("merged_openalex_ids") or []
            )
            existing_ids.discard("")
            if candidate_ids & existing_ids or same_publication(work, existing):
                # A concurrent equivalent candidate may have completed while
                # this worker was collecting.  Keep one canonical package and
                # report it as a successful handoff instead of creating a
                # second random-ID directory.
                canonical_id = str(existing["openmpra_id"])
                work["openmpra_id"] = canonical_id
                shutil.rmtree(package_dir, ignore_errors=True)
                return DB_ROOT / canonical_id, []

        destination = DB_ROOT / openmpra_id
        if destination.exists() or destination.is_symlink():
            return None, [f"database destination already exists: {destination}"]
        try:
            shutil.move(str(package_dir), str(destination))
        except OSError as exc:
            return None, [f"could not move package into {destination}: {exc}"]
    return destination, []


def database_study_records() -> list[dict[str, Any]]:
    """Treat existing package metadata as completed MPRA outcomes."""

    records: list[dict[str, Any]] = []
    if not DB_ROOT.is_dir() or DB_ROOT.is_symlink():
        return records
    try:
        directories = list(DB_ROOT.iterdir())
    except OSError as exc:
        raise RuntimeError(f"Could not inspect {DB_ROOT}: {exc}") from exc

    for directory in directories:
        if directory.is_symlink() or not directory.is_dir():
            continue
        metadata_path = directory / "metadata.json"
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if not isinstance(metadata, dict):
            continue

        openalex_ids = metadata.get("openalex_ids")
        openmpra_id = str(metadata.get("openmpra_id") or directory.name)
        if (
            not OPENMPRA_ID_RE.fullmatch(openmpra_id)
            or not isinstance(openalex_ids, list)
            or not openalex_ids
        ):
            continue
        normalized_ids = [normalize_work_id(value) for value in openalex_ids]
        normalized_ids = [
            value for value in normalized_ids if re.fullmatch(r"W\d+", value)
        ]
        if not normalized_ids:
            continue
        dois = []
        for link in metadata.get("links") or []:
            link_text = str(link)
            marker = "doi.org/"
            if marker not in link_text.casefold():
                continue
            doi = normalized_doi(link_text)
            if doi and doi not in dois:
                dois.append(doi)

        records.append(
            {
                "record_type": "database_package",
                "openalex_id": normalized_ids[0],
                "merged_openalex_ids": normalized_ids[1:],
                "openmpra_id": openmpra_id,
                "title": metadata.get("name", ""),
                "authors": metadata.get("authors", []),
                "doi": dois[0] if dois else "",
                "dois": dois,
                "assay_classification": "MPRA",
                "status": "completed",
                "package_status": "moved",
                "db_path": str(directory.relative_to(PROJECT_ROOT)),
            }
        )
    return records

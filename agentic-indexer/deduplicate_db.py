#!/usr/bin/env python3
"""Consolidate duplicate study packages without deleting source data.

The tool is dry-run by default.  ``--apply`` keeps every removed directory in
an adjacent timestamped backup, merges non-conflicting source artifacts into
one canonical package per publication, and compacts repeated paused attempts
in ``results.jsonl``.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
from typing import Any

from openmpra_config import (
    DB_ROOT,
    DEFAULT_MAX_PACKAGE_BYTES,
    PROJECT_ROOT,
    RESULTS_PATH,
)
from openmpra_utils import normalize_work_id, normalized_doi, normalized_title


@dataclass(frozen=True)
class Package:
    path: Path
    metadata: dict[str, Any]
    openalex_ids: tuple[str, ...]
    dois: tuple[str, ...]
    name_key: str


def metadata_dois(metadata: dict[str, Any]) -> tuple[str, ...]:
    values: list[str] = []
    for link in metadata.get("links") or []:
        if "doi.org/" not in str(link).casefold():
            continue
        value = normalized_doi(link)
        if value and value not in values:
            values.append(value)
    return tuple(values)


def load_packages() -> list[Package]:
    packages: list[Package] = []
    if not DB_ROOT.is_dir() or DB_ROOT.is_symlink():
        return packages
    for path in sorted(DB_ROOT.iterdir()):
        if path.is_symlink() or not path.is_dir():
            continue
        metadata_path = path / "metadata.json"
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if not isinstance(metadata, dict):
            continue
        ids = tuple(
            normalized
            for value in metadata.get("openalex_ids") or []
            if (normalized := normalize_work_id(value))
        )
        if not ids:
            continue
        packages.append(
            Package(
                path=path,
                metadata=metadata,
                openalex_ids=ids,
                dois=metadata_dois(metadata),
                name_key=normalized_title(metadata.get("name")),
            )
        )
    return packages


def duplicate_groups(packages: list[Package]) -> list[list[Package]]:
    """Find connected duplicate groups by name, OpenAlex ID, or DOI."""

    parents = list(range(len(packages)))

    def find(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(first: int, second: int) -> None:
        first_root, second_root = find(first), find(second)
        if first_root != second_root:
            parents[second_root] = first_root

    owners: dict[tuple[str, str], int] = {}
    for index, package in enumerate(packages):
        tokens = {("name", package.name_key)}
        tokens.update(("openalex", value) for value in package.openalex_ids)
        tokens.update(("doi", value) for value in package.dois)
        for token in tokens:
            previous = owners.get(token)
            if previous is not None:
                union(index, previous)
            else:
                owners[token] = index

    groups: dict[int, list[Package]] = defaultdict(list)
    for index, package in enumerate(packages):
        groups[find(index)].append(package)
    return [group for group in groups.values() if len(group) > 1]


def file_manifest(root: Path) -> dict[str, tuple[int, str]]:
    manifest: dict[str, tuple[int, str]] = {}
    for base, _, names in os.walk(root, followlinks=False):
        for name in names:
            if name == "metadata.json":
                continue
            path = Path(base) / name
            if path.is_symlink() or not path.is_file():
                continue
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            manifest[path.relative_to(root).as_posix()] = (path.stat().st_size, digest)
    return manifest


def package_score(package: Package) -> tuple[int, int, str]:
    manifest = file_manifest(package.path)
    return (
        sum(size for size, _ in manifest.values()),
        len(manifest),
        package.path.name,
    )


def canonical_for(group: list[Package]) -> Package:
    return max(group, key=package_score)


def merged_metadata(canonical: Package, group: list[Package]) -> dict[str, Any]:
    result = dict(canonical.metadata)
    ids: list[str] = []
    links: list[str] = []
    for package in group:
        for value in package.metadata.get("openalex_ids") or []:
            value = normalize_work_id(value)
            if value and value not in ids:
                ids.append(value)
        for value in package.metadata.get("links") or []:
            value = str(value)
            if value and value not in links:
                links.append(value)
    result["openalex_ids"] = ids
    result["links"] = links
    result["openmpra_id"] = canonical.path.name
    existing_comment = str(result.get("comments") or "").rstrip()
    merged_ids = [package.path.name for package in group if package != canonical]
    note = (
        "Database maintenance consolidated duplicate study packages "
        f"{', '.join(merged_ids)} into {canonical.path.name}; all non-conflicting "
        "source-native artifacts were retained."
    )
    result["comments"] = f"{existing_comment}\n\n{note}".strip()
    result["last_updated"] = datetime.now(timezone.utc).isoformat()
    return result


def write_json_atomic(path: Path, payload: Any) -> None:
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def plan_group(group: list[Package]) -> tuple[Package, dict[str, dict[str, Any]]]:
    canonical = canonical_for(group)
    manifests = {package.path.name: file_manifest(package.path) for package in group}
    canonical_manifest = manifests[canonical.path.name]
    paths: dict[str, list[tuple[str, int, str]]] = defaultdict(list)
    for package in group:
        for relative, (size, digest) in manifests[package.path.name].items():
            paths[relative].append((package.path.name, size, digest))

    conflicts = {
        relative: values
        for relative, values in paths.items()
        if relative != "full_text.txt"
        and len({digest for _, _, digest in values}) > 1
    }
    union_bytes = sum(max(size for _, size, _ in values) for values in paths.values())
    return canonical, {
        "members": [package.path.name for package in group],
        "canonical": canonical.path.name,
        "union_bytes": union_bytes,
        "source_files": len(paths),
        "conflicts": conflicts,
        "canonical_files": len(canonical_manifest),
    }


def rewrite_results(mapping: dict[str, str], backup_root: Path) -> dict[str, int]:
    if not RESULTS_PATH.is_file():
        return {"input_lines": 0, "output_lines": 0, "paused_removed": 0}

    backup_path = backup_root / "results.jsonl.before-dedup"
    shutil.copy2(RESULTS_PATH, backup_path)
    rows: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    invalid = 0
    with RESULTS_PATH.open(encoding="utf-8") as handle:
        for line in handle:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                invalid += 1
                continue
            if not isinstance(row, dict):
                invalid += 1
                continue
            if row.get("record_type") == "final_status_summary":
                summaries.append(row)
                continue
            if row.get("record_type") == "agent_attempt":
                old_id = row.get("openmpra_id")
                if old_id in mapping:
                    row["openmpra_id"] = mapping[old_id]
                    row["db_path"] = f"agentic-indexer/db/{mapping[old_id]}"
                rows.append(row)

    latest_status: dict[str, str] = {}
    for row in rows:
        if row.get("openalex_id"):
            latest_status[str(row["openalex_id"])] = str(row.get("status"))

    compacted: list[dict[str, Any]] = []
    kept_paused: set[str] = set()
    paused_removed = 0
    for row in rows:
        if row.get("status") == "paused":
            work_id = str(row.get("openalex_id") or "")
            if latest_status.get(work_id) != "paused" or work_id in kept_paused:
                paused_removed += 1
                continue
            kept_paused.add(work_id)
        compacted.append(row)

    if summaries:
        summary = summaries[-1]
        for row in summary.get("final_statuses") or []:
            if isinstance(row, dict):
                old_id = row.get("openmpra_id")
                if old_id in mapping:
                    canonical_id = mapping[old_id]
                    row["openmpra_id"] = canonical_id
                    row["db_path"] = f"agentic-indexer/db/{canonical_id}"
        summary["repair_note"] = (
            "Duplicate paused attempts were compacted and duplicate package IDs "
            "were mapped to their canonical database package."
        )
        compacted.append(summary)

    temporary = RESULTS_PATH.with_name(f".{RESULTS_PATH.name}.{os.getpid()}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            for row in compacted:
                handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")))
                handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(RESULTS_PATH)
    finally:
        temporary.unlink(missing_ok=True)
    return {
        "input_lines": len(rows) + len(summaries) + invalid,
        "output_lines": len(compacted),
        "paused_removed": paused_removed,
        "invalid_removed": invalid,
    }


def apply_groups(groups: list[list[Package]], backup_root: Path) -> dict[str, str]:
    mapping: dict[str, str] = {}
    package_backup = backup_root / "packages"
    package_backup.mkdir(parents=True, exist_ok=False)

    for group in groups:
        canonical, plan = plan_group(group)
        if plan["conflicts"]:
            raise RuntimeError(
                f"Refusing to merge {canonical.path.name}: conflicting source files "
                + ", ".join(sorted(plan["conflicts"]))
            )
        if plan["union_bytes"] > DEFAULT_MAX_PACKAGE_BYTES:
            raise RuntimeError(
                f"Refusing to merge {canonical.path.name}: union package exceeds "
                f"{DEFAULT_MAX_PACKAGE_BYTES} bytes"
            )

        canonical_metadata_backup = backup_root / f"{canonical.path.name}.metadata.json"
        shutil.copy2(canonical.path / "metadata.json", canonical_metadata_backup)
        duplicate_packages = [package for package in group if package != canonical]
        for package in duplicate_packages:
            shutil.move(str(package.path), str(package_backup / package.path.name))
            mapping[package.path.name] = canonical.path.name

        for package in duplicate_packages:
            source_root = package_backup / package.path.name
            for relative in file_manifest(source_root):
                if relative == "full_text.txt":
                    continue
                destination = canonical.path / relative
                if destination.exists():
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source_root / relative, destination)

        write_json_atomic(canonical.path / "metadata.json", merged_metadata(canonical, group))

    return mapping


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="apply the consolidation; otherwise only print the plan",
    )
    parser.add_argument(
        "--backup-dir",
        type=Path,
        help="explicit adjacent backup directory used with --apply",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    packages = load_packages()
    groups = duplicate_groups(packages)
    if not groups:
        print(f"No duplicate package groups found in {DB_ROOT}.")
        if args.apply and RESULTS_PATH.is_file():
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            backup_root = args.backup_dir or PROJECT_ROOT.parent / f"{PROJECT_ROOT.name}-db-dedup-backup-{timestamp}"
            if backup_root.exists():
                raise SystemExit(f"Backup directory already exists: {backup_root}")
            backup_root.mkdir(parents=True)
            log_stats = rewrite_results({}, backup_root)
            write_json_atomic(
                backup_root / "manifest.json",
                {
                    "created_at_utc": datetime.now(timezone.utc).isoformat(),
                    "database": str(DB_ROOT),
                    "mapping_duplicate_to_canonical": {},
                    "log_rewrite": log_stats,
                },
            )
            print(f"Compacted the runtime log; backup preserved at {backup_root}.")
        return 0

    plans = [plan_group(group) for group in groups]
    for _, plan in plans:
        print(
            f"{plan['canonical']}: {len(plan['members'])} packages -> "
            f"{plan['source_files']} source files, "
            f"{plan['union_bytes']} bytes"
        )
        print("  members: " + ", ".join(plan["members"]))
        if plan["conflicts"]:
            print("  CONFLICTS: " + ", ".join(sorted(plan["conflicts"])))
    if not args.apply:
        print("Dry run only; use --apply to consolidate with a recoverable backup.")
        return 0

    blocked = [
        plan
        for _, plan in plans
        if plan["conflicts"] or plan["union_bytes"] > DEFAULT_MAX_PACKAGE_BYTES
    ]
    if blocked:
        raise SystemExit(
            "Refusing to apply a partial consolidation; resolve the reported "
            "conflicts or package-size limits first."
        )

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_root = args.backup_dir or PROJECT_ROOT.parent / f"{PROJECT_ROOT.name}-db-dedup-backup-{timestamp}"
    if backup_root.exists():
        raise SystemExit(f"Backup directory already exists: {backup_root}")
    backup_root.mkdir(parents=True)
    mapping = apply_groups(groups, backup_root)
    log_stats = rewrite_results(mapping, backup_root)
    manifest = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "database": str(DB_ROOT),
        "mapping_duplicate_to_canonical": mapping,
        "log_rewrite": log_stats,
    }
    write_json_atomic(backup_root / "manifest.json", manifest)
    print(f"Applied consolidation; backup preserved at {backup_root}.")
    print(json.dumps(log_stats, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

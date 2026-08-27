"""Resumable attempt logging, summaries, and candidate orchestration."""

from __future__ import annotations

import concurrent.futures
from collections import Counter
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from openmpra_agent import agent_record, run_agent
from openmpra_config import (
    DB_ROOT,
    LABELS,
    OPENMPRA_ID_RE,
    RESULTS_PATH,
    SUMMARY_RECORD_TYPE,
    USAGE_PAUSE_PATH,
)
from openmpra_package import database_study_records
from openmpra_selector import deduplicate_publications
from openmpra_utils import (
    generate_openmpra_id,
    normalize_work_id,
    same_publication,
    tail,
    utc_now,
)


def record_assay_classification(record: dict[str, Any]) -> str | None:
    """Read the new classification field, with compatibility for old logs."""

    value = record.get("assay_classification")
    if value in LABELS:
        return value
    legacy_value = record.get("label")
    return legacy_value if legacy_value in LABELS else None


def result_records_from_log() -> list[dict[str, Any]]:
    """Read candidate attempts, ignoring compact summary records."""

    records: list[dict[str, Any]] = []
    if not RESULTS_PATH.is_file():
        return records
    try:
        with RESULTS_PATH.open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    # A process interrupted during a write leaves an
                    # incomplete final line; the corresponding work is safe
                    # to retry.
                    continue
                if not isinstance(record, dict):
                    continue
                if record.get("record_type") == SUMMARY_RECORD_TYPE:
                    continue
                if record.get("openalex_id"):
                    records.append(record)
    except OSError as exc:
        raise RuntimeError(f"Could not read {RESULTS_PATH}: {exc}") from exc
    return records


def completed_result_records(retry_unavailable: bool = False) -> list[dict[str, Any]]:
    """Read terminal outcomes without conflating assay and package status."""

    def has_completed_outcome(record: dict[str, Any]) -> bool:
        if record.get("status") != "completed":
            return False
        classification = record_assay_classification(record)
        if classification is None:
            return False
        if classification == "Not MPRA":
            return True
        if classification == "Uncertain":
            return not retry_unavailable

        package_status = record.get("package_status")
        if package_status == "moved":
            openmpra_id = str(record.get("openmpra_id") or "").strip()
            if not OPENMPRA_ID_RE.fullmatch(openmpra_id):
                return False
            return (DB_ROOT / openmpra_id).is_dir()

        # A clear MPRA classification is terminal when package collection was
        # unavailable or over the per-package limits. It is not a negative;
        # --retry-unavailable lets a later run revisit it.
        return package_status in {
            "incomplete",
            "not_created",
            "not_applicable",
        } and not retry_unavailable

    return [record for record in result_records_from_log() if has_completed_outcome(record)]


def completed_result_ids(records: list[dict[str, Any]]) -> set[str]:
    """Return every OpenAlex ID represented by completed records."""

    completed: set[str] = set()
    for record in records:
        work_ids = [record.get("openalex_id")]
        work_ids.extend(record.get("merged_openalex_ids") or [])
        for raw_work_id in work_ids:
            work_id = normalize_work_id(raw_work_id)
            if work_id:
                completed.add(work_id)
    return completed


def record_work_ids(record: dict[str, Any]) -> set[str]:
    """Return all OpenAlex IDs represented by one attempt or package."""

    values = [record.get("openalex_id")]
    values.extend(record.get("merged_openalex_ids") or [])
    return {
        work_id
        for value in values
        if (work_id := normalize_work_id(value))
    }


def work_matches_record(work: dict[str, Any], record: dict[str, Any]) -> bool:
    """Match a selected work to an attempt, including merged versions."""

    work_ids = {normalize_work_id(work.get("openalex_id"))}
    work_ids.update(
        normalize_work_id(value) for value in work.get("merged_openalex_ids") or []
    )
    work_ids.discard("")
    if work_ids & record_work_ids(record):
        return True
    return same_publication(work, record)


def next_attempt_number(work: dict[str, Any], records: list[dict[str, Any]]) -> int:
    """Choose the next monotonic attempt number for one publication."""

    matching_attempts: list[int] = []
    fallback_count = 0
    for record in records:
        if not work_matches_record(work, record):
            continue
        raw_attempt = record.get("attempt_number")
        try:
            attempt = int(raw_attempt)
        except (TypeError, ValueError):
            attempt = 0
        if attempt > 0:
            matching_attempts.append(attempt)
        else:
            fallback_count += 1
    return max(max(matching_attempts or [0]), fallback_count) + 1


def latest_record_for_work(
    work: dict[str, Any],
    attempt_records: list[dict[str, Any]],
    database_records: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Return the final state for a work after retries and handoffs."""

    # A package already present in db/ is authoritative even if an older log
    # entry described an incomplete collection.
    database_matches = [
        record for record in database_records if work_matches_record(work, record)
    ]
    if database_matches:
        return database_matches[-1]

    attempt_matches = [
        record for record in attempt_records if work_matches_record(work, record)
    ]
    return attempt_matches[-1] if attempt_matches else None


def compact_status_row(
    work: dict[str, Any],
    record: dict[str, Any] | None,
) -> dict[str, Any]:
    """Build one small per-work row for the final JSONL summary."""

    if record is None:
        return {
            "openalex_id": work.get("openalex_id", ""),
            "assay_classification": None,
            "status": "pending",
            "package_status": "not_started",
        }

    row: dict[str, Any] = {
        "openalex_id": work.get("openalex_id", ""),
        "assay_classification": record_assay_classification(record),
        "status": record.get("status", "unknown"),
        "package_status": record.get("package_status", "unknown"),
    }
    if record.get("openmpra_id"):
        row["openmpra_id"] = record["openmpra_id"]
    if record.get("attempt_number") is not None:
        row["attempt_number"] = record["attempt_number"]
    if record.get("db_path"):
        row["db_path"] = record["db_path"]
    if record.get("error") and record.get("status") != "completed":
        row["error"] = tail(str(record["error"]), 280).replace("\n", " | ")
    return row


def append_final_status_summary(
    output: Any,
    works: list[dict[str, Any]],
    prior_attempt_records: list[dict[str, Any]],
    run_attempt_records: list[dict[str, Any]],
    database_records: list[dict[str, Any]],
    skipped_this_run: int,
    classification_timeout_seconds: int,
    collection_timeout_seconds: int,
    max_package_bytes: int,
    max_single_file_bytes: int,
    max_package_files: int,
    max_agent_workspace_bytes: int,
    retry_unavailable: bool,
    paused_this_run: bool = False,
    usage_resume_at_utc: str | None = None,
) -> dict[str, Any]:
    """Append one compact, retry-collapsed status record to results.jsonl."""

    attempt_records = prior_attempt_records + run_attempt_records
    rows = [
        compact_status_row(
            work,
            latest_record_for_work(work, attempt_records, database_records),
        )
        for work in works
    ]
    classification_counts = Counter(
        row["assay_classification"] or "Unknown" for row in rows
    )
    status_counts = Counter(row["status"] for row in rows)
    package_status_counts = Counter(row["package_status"] for row in rows)
    failed_this_run = sum(
        record.get("status") not in {"completed", "paused"}
        for record in run_attempt_records
    )
    paused_records = sum(
        record.get("status") == "paused" for record in run_attempt_records
    )
    summary = {
        "record_type": SUMMARY_RECORD_TYPE,
        "summary_version": 1,
        "run_id": str(uuid.uuid4()),
        "generated_at_utc": utc_now(),
        "selected_unique_works": len(works),
        "processed_this_run": len(run_attempt_records),
        "skipped_this_run": skipped_this_run,
        "failed_this_run": failed_this_run,
        "paused_this_run": paused_records,
        "paused": paused_this_run,
        "classification_counts": dict(classification_counts),
        "status_counts": dict(status_counts),
        "package_status_counts": dict(package_status_counts),
        "retry_unavailable": retry_unavailable,
        "budgets_seconds": {
            "classification": classification_timeout_seconds,
            "collection": collection_timeout_seconds,
        },
        "storage_limits_bytes": {
            "package": max_package_bytes,
            "single_file": max_single_file_bytes,
            "package_files": max_package_files,
            "agent_workspace": max_agent_workspace_bytes,
        },
        "final_statuses": rows,
    }
    if usage_resume_at_utc:
        summary["usage_resume_at_utc"] = usage_resume_at_utc
    output.write(json.dumps(summary, ensure_ascii=False, separators=(",", ":")) + "\n")
    output.flush()
    return summary


def write_usage_pause_state(record: dict[str, Any]) -> None:
    """Atomically publish account/rate-limit state for the supervisor."""

    pause_reason = str(record.get("pause_reason") or "account_usage")

    payload = {
        "record_type": "usage_pause",
        "detected_at_utc": utc_now(),
        "pause_reason": pause_reason,
        "resume_at_utc": record.get("usage_resume_at_utc"),
        "openalex_id": record.get("openalex_id"),
        "error": str(
            record.get("error")
            or (
                "Codex request rate limit reached"
                if pause_reason == "rate_limit"
                else "Codex account usage limit reached"
            )
        )[:800],
    }
    temporary_path = USAGE_PAUSE_PATH.with_name(
        f".{USAGE_PAUSE_PATH.name}.{os.getpid()}.tmp"
    )
    USAGE_PAUSE_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        with temporary_path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary_path.replace(USAGE_PAUSE_PATH)
    finally:
        temporary_path.unlink(missing_ok=True)


def clear_usage_pause_state() -> None:
    """Remove stale quota state after a run that is no longer paused."""

    USAGE_PAUSE_PATH.unlink(missing_ok=True)


def progress_bar(total: int, processed: int, active: int) -> None:
    width = 34
    fraction = 1.0 if total == 0 else min(1.0, processed / total)
    filled = int(width * fraction)
    bar = "=" * filled + ">" * (filled < width) + " " * max(0, width - filled - 1)
    sys.stderr.write(
        f"\rEvaluating [{bar}] {processed}/{total} "
        f"({fraction * 100:5.1f}%; {active} active)"
    )
    sys.stderr.flush()


def assign_openmpra_ids(works: list[dict[str, Any]]) -> None:
    """Assign unique random study IDs to this run's pending works."""

    reserved_ids: set[str] = set()
    if DB_ROOT.is_dir():
        try:
            reserved_ids.update(path.name for path in DB_ROOT.iterdir())
        except OSError as exc:
            raise RuntimeError(f"Could not inspect {DB_ROOT}: {exc}") from exc

    for work in works:
        while True:
            candidate = generate_openmpra_id()
            if candidate not in reserved_ids:
                break
        work["openmpra_id"] = candidate
        reserved_ids.add(candidate)


def evaluate_new_works(
    works: list[dict[str, Any]],
    prompt_template: str,
    definition_text: str,
    format_text: str,
    workers: int,
    classification_timeout_seconds: int,
    collection_timeout_seconds: int,
    max_package_bytes: int,
    max_single_file_bytes: int,
    max_package_files: int,
    max_agent_workspace_bytes: int,
    retry_unavailable: bool = False,
    probe_only: bool = False,
) -> tuple[int, int, int, bool]:
    """Evaluate unseen works with bounded concurrency and pause-aware resume."""

    # This protects runs using a legacy cache and also prevents two equivalent
    # publication versions from being handed to separate workers in one run.
    works = deduplicate_publications(works)

    prior_attempt_records = result_records_from_log()
    completed_records = completed_result_records(retry_unavailable=retry_unavailable)
    database_records = database_study_records()
    completed_records = completed_records + database_records
    completed_ids = completed_result_ids(completed_records)

    def already_completed(work: dict[str, Any]) -> bool:
        if work["openalex_id"] in completed_ids:
            return True
        # A prior result may refer to a preprint ID while the current row is
        # its journal ID.
        return any(same_publication(work, record) for record in completed_records)

    all_pending = [work for work in works if not already_completed(work)]
    skipped = len(works) - len(all_pending)
    pending = all_pending[:1] if probe_only else all_pending

    if not pending:
        progress_bar(len(works), len(works), 0)
        clear_usage_pause_state()
        RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        with RESULTS_PATH.open("a", encoding="utf-8") as output:
            append_final_status_summary(
                output,
                works,
                prior_attempt_records,
                [],
                database_records,
                skipped,
                classification_timeout_seconds,
                collection_timeout_seconds,
                max_package_bytes,
                max_single_file_bytes,
                max_package_files,
                max_agent_workspace_bytes,
                retry_unavailable,
            )
        sys.stderr.write(
            "\nNo work to do: all selected works already have completed results.\n"
        )
        return 0, skipped, 0, False

    assign_openmpra_ids(pending)
    attempt_numbers = {
        work["openalex_id"]: next_attempt_number(work, prior_attempt_records)
        for work in pending
    }

    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    processed = skipped
    failed = 0
    moved = 0
    paused = False
    pause_record: dict[str, Any] | None = None
    run_attempt_records: list[dict[str, Any]] = []
    progress_bar(len(works), processed, min(workers, len(pending)))
    with RESULTS_PATH.open("a", encoding="utf-8") as output:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            pending_works = iter(pending)
            futures: dict[
                concurrent.futures.Future[Any], dict[str, Any]
            ] = {}

            def submit_next() -> bool:
                if paused:
                    return False
                try:
                    work = next(pending_works)
                except StopIteration:
                    return False
                future = pool.submit(
                    run_agent,
                    work,
                    prompt_template,
                    definition_text,
                    format_text,
                    classification_timeout_seconds,
                    collection_timeout_seconds,
                    attempt_numbers[work["openalex_id"]],
                    max_package_bytes,
                    max_single_file_bytes,
                    max_package_files,
                    max_agent_workspace_bytes,
                )
                futures[future] = work
                return True

            for _ in range(min(workers, len(pending))):
                submit_next()

            while futures:
                done, _ = concurrent.futures.wait(
                    futures,
                    return_when=concurrent.futures.FIRST_COMPLETED,
                )
                completed_count = 0
                for future in done:
                    work = futures.pop(future)
                    if future.cancelled():
                        continue
                    try:
                        record = future.result()
                    except Exception as exc:  # Defensive fallback around worker code.
                        started = time.monotonic()
                        record = agent_record(
                            work,
                            assay_classification=None,
                            classification_response="",
                            collection_response="",
                            status="failed",
                            error=f"{type(exc).__name__}: {exc}",
                            returncode=None,
                            started=started,
                            classification_status="not_run",
                            collection_status="not_run",
                            classification_duration_seconds=0.0,
                            collection_duration_seconds=0.0,
                            attempt_number=attempt_numbers[work["openalex_id"]],
                            package_status="agent_exception",
                        )
                    completed_count += 1
                    if record.get("package_status") == "moved":
                        moved += 1
                    is_paused_record = bool(
                        record.get("pause_reason") or record.get("status") == "paused"
                    )
                    if is_paused_record:
                        paused = True
                        pause_record = pause_record or record
                    elif record.get("status") != "completed":
                        failed += 1
                        if failed <= 10:
                            error = (record.get("error") or "unknown error").replace(
                                "\n", " | "
                            )
                            sys.stderr.write(
                                f"\nAgent failed for {work['openalex_id']} "
                                f"({work.get('title', 'Untitled')}): {error[:500]}\n"
                            )
                        elif failed == 11:
                            sys.stderr.write(
                                "\nAdditional agent failures will be summarized at the end.\n"
                            )
                    # A failed recovery probe must update the pause state but
                    # must not append another copy of the same paused attempt.
                    suppress_probe_pause = probe_only and is_paused_record
                    if not suppress_probe_pause:
                        run_attempt_records.append(record)
                        output.write(json.dumps(record, ensure_ascii=False) + "\n")
                        output.flush()
                    processed += 1
                    progress_bar(len(works), processed, len(futures))

                if paused:
                    # Never start queued work after quota exhaustion. Running
                    # work is allowed to finish so successful records remain
                    # durable, but cancelled work remains pending for resume.
                    for future in list(futures):
                        if future.cancel():
                            futures.pop(future)
                else:
                    for _ in range(completed_count):
                        submit_next()

        if paused and pause_record is not None:
            write_usage_pause_state(pause_record)
        else:
            clear_usage_pause_state()

        if not (probe_only and paused):
            append_final_status_summary(
                output,
                works,
                prior_attempt_records,
                run_attempt_records,
                database_records,
                skipped,
                classification_timeout_seconds,
                collection_timeout_seconds,
                max_package_bytes,
                max_single_file_bytes,
                max_package_files,
                max_agent_workspace_bytes,
                retry_unavailable,
                paused_this_run=paused,
                usage_resume_at_utc=(
                    pause_record.get("usage_resume_at_utc")
                    if pause_record is not None
                    else None
                ),
            )

    sys.stderr.write("\n")
    sys.stderr.write(
        f"Processed {len(run_attempt_records)} pending works; skipped {skipped} completed works.\n"
    )
    if moved:
        sys.stderr.write(f"Moved {moved} validated MPRA package(s) into {DB_ROOT}.\n")
    if paused:
        pause_reason = str((pause_record or {}).get("pause_reason") or "account_usage")
        pause_label = (
            "account usage exhaustion"
            if pause_reason == "account_usage"
            else "transient request rate limiting"
        )
        sys.stderr.write(
            f"Codex {pause_label}; the run is paused before any more work is "
            "scheduled.\n"
        )
    if failed:
        sys.stderr.write(
            f"{failed} evaluations failed or timed out; they will be retried on the next run.\n"
        )
    return len(run_attempt_records), skipped, failed, paused

#!/usr/bin/env python3
"""Select OpenAlex candidates and classify them as MPRA or Not MPRA."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import sys
import threading
import tempfile
import time
import uuid
from typing import Any

from openai import OpenAI

from full_text import FullTextResult, retrieve_full_text, save_abstract
from openai_classifier import ClassificationError, classify_paper, screen_abstract
from openmpra_config import (
    CANDIDATES_PATH,
    CLASSIFICATIONS,
    DEFAULT_API_RETRIES,
    DEFAULT_API_TIMEOUT_SECONDS,
    DEFAULT_FULL_TEXT_TIMEOUT_SECONDS,
    DEFAULT_MAX_DOWNLOAD_BYTES,
    DEFAULT_MAX_EVIDENCE_CHARS,
    DEFAULT_WORKERS,
    DEFINITION_PATH,
    ENV_PATH,
    FULL_TEXT_CACHE_PATH,
    OPENAI_MODEL,
    OPENAI_REASONING_EFFORT,
    RESULTS_PATH,
)
from openmpra_selector import print_works, selected_works
from openmpra_utils import load_env_file, normalize_work_id, utc_now


# This is the selector query used by the earlier OpenMPRA discovery work:
# enumerate works citing these nine anchor publications, then deduplicate
# publication versions before classification.
CORE_SELECTOR = (
    "W2023386301",  # Melnikov et al. 2012, enhancer MPRA
    "W2077874719",  # Arnold et al. 2013, STARR-seq
    "W655820313",  # MPRA-focused methods/review anchor
    "W2970956693",  # MPRAnalyze
    "W2132224717",  # Patwardhan et al. 2009, synthetic saturation mutagenesis
    "W2166691503",  # White et al. 2013, in-vivo enhancer assay
    "W2955231772",  # Sample et al. 2019, 5'-UTR translation assay
    "W2061942838",  # Zhao et al. 2014, 3'-UTR functional annotation
    "W2783144851",  # PTRE-seq
)
EXCEPTION_ID = "W2132224717"
EXCEPTION_TITLE = (
    "High-resolution analysis of DNA regulatory elements by synthetic "
    "saturation mutagenesis"
)
EXCEPTION_AUTHORS = [
    "Rupali P. Patwardhan",
    "Choli Lee",
    "Oren Litvin",
    "David L. Young",
    "Dana Pe'er",
    "Jay Shendure",
]
EXCEPTION_DOI = "https://doi.org/10.1038/nbt.1589"
EXCEPTION_YEAR = 2009


def selector_ids() -> list[str]:
    """Return the embedded selector after checking it has no duplicates."""

    ids = [normalize_work_id(work_id) for work_id in CORE_SELECTOR]
    if len(ids) != len(set(ids)):
        raise ValueError("The embedded selector contains duplicate OpenAlex IDs")
    return ids


def positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be an integer") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return parsed


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workers",
        type=positive_int,
        default=DEFAULT_WORKERS,
        help=f"parallel full-text/API workers (default: {DEFAULT_WORKERS})",
    )
    parser.add_argument(
        "--limit",
        type=positive_int,
        help="classify only the first N selected works; useful for a smoke test",
    )
    parser.add_argument(
        "--no-exception",
        action="store_true",
        help="omit the explicit DS0135 selector exception",
    )
    parser.add_argument(
        "--select-only",
        action="store_true",
        help="write candidates.json and print candidates without calling OpenAI",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="candidate output format for --select-only (default: text)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=RESULTS_PATH,
        help=f"JSONL classification output (default: {RESULTS_PATH})",
    )
    parser.add_argument(
        "--candidates-output",
        type=Path,
        default=CANDIDATES_PATH,
        help=f"selected candidate JSON (default: {CANDIDATES_PATH})",
    )
    parser.add_argument(
        "--refresh-candidates",
        action="store_true",
        help="query OpenAlex again instead of reusing the saved candidate snapshot",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=FULL_TEXT_CACHE_PATH,
        help=f"full-text cache directory (default: {FULL_TEXT_CACHE_PATH})",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="do not read or write the full-text or abstract cache",
    )
    parser.add_argument(
        "--full-text-timeout",
        type=positive_int,
        default=DEFAULT_FULL_TEXT_TIMEOUT_SECONDS,
        metavar="SECONDS",
        help=f"timeout for each paper source (default: {DEFAULT_FULL_TEXT_TIMEOUT_SECONDS})",
    )
    parser.add_argument(
        "--api-timeout",
        type=positive_int,
        default=DEFAULT_API_TIMEOUT_SECONDS,
        metavar="SECONDS",
        help=f"OpenAI request timeout (default: {DEFAULT_API_TIMEOUT_SECONDS})",
    )
    parser.add_argument(
        "--max-download-mib",
        type=positive_int,
        default=DEFAULT_MAX_DOWNLOAD_BYTES // 1024**2,
        metavar="MIB",
        help="maximum bytes downloaded from one source (default: 30 MiB)",
    )
    parser.add_argument(
        "--max-evidence-chars",
        type=positive_int,
        default=DEFAULT_MAX_EVIDENCE_CHARS,
        metavar="COUNT",
        help=f"maximum extracted text sent to the model (default: {DEFAULT_MAX_EVIDENCE_CHARS})",
    )
    parser.add_argument(
        "--model",
        default=OPENAI_MODEL,
        help=f"OpenAI model (default: {OPENAI_MODEL})",
    )
    parser.add_argument(
        "--reasoning-effort",
        choices=("none", "low", "medium", "high", "xhigh", "max"),
        default=OPENAI_REASONING_EFFORT,
        help=f"GPT-5.6 reasoning effort (default: {OPENAI_REASONING_EFFORT})",
    )
    parser.add_argument(
        "--api-retries",
        type=positive_int,
        default=DEFAULT_API_RETRIES,
        help=f"attempts for retryable OpenAI failures (default: {DEFAULT_API_RETRIES})",
    )
    parser.add_argument(
        "--rerun-completed",
        action="store_true",
        help="classify every selected work even if it is already completed in the output",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help=(
            "replace the classification output, refresh candidates, and do not "
            "resume prior records"
        ),
    )
    return parser.parse_args()


def _write_candidates(path: Path, works: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            json.dump(works, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        temporary_path.replace(path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except FileNotFoundError:
                pass


def _load_candidates(path: Path) -> list[dict[str, Any]]:
    """Load the atomic candidate snapshot used to resume future runs."""

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not read candidate snapshot {path}: {exc}") from exc
    if not isinstance(payload, list):
        raise RuntimeError(f"Candidate snapshot {path} is not a JSON list")

    works: list[dict[str, Any]] = []
    for index, work in enumerate(payload, start=1):
        if not isinstance(work, dict) or not normalize_work_id(work.get("openalex_id")):
            raise RuntimeError(
                f"Candidate snapshot {path} has an invalid work at position {index}"
            )
        works.append(work)
    return works


def _load_completed_ids(path: Path) -> set[str]:
    completed: set[str] = set()
    if not path.is_file():
        return completed
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise RuntimeError(f"Could not read prior output {path}: {exc}") from exc

    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            print(
                f"Warning: ignoring invalid JSON on line {line_number} of {path}",
                file=sys.stderr,
            )
            continue
        if not isinstance(record, dict):
            continue
        if record.get("status") != "completed" or record.get("classification") not in CLASSIFICATIONS:
            continue
        values = [record.get("openalex_id")]
        values.extend(record.get("merged_openalex_ids") or [])
        completed.update(
            work_id
            for value in values
            if (work_id := normalize_work_id(value))
        )
    return completed


def _base_record(work: dict[str, Any], run_id: str) -> dict[str, Any]:
    return {
        "record_type": "mpra_classification",
        "run_id": run_id,
        "openalex_id": work.get("openalex_id", ""),
        "merged_openalex_ids": work.get("merged_openalex_ids", []),
        "title": work.get("title", ""),
        "authors": work.get("authors", []),
        "doi": work.get("doi", ""),
        "publication_year": work.get("publication_year"),
        "matched_by": work.get("matched_by", []),
    }


def _retrieval_fields(
    retrieval: FullTextResult,
    abstract: str,
    full_text_requested: bool = True,
) -> dict[str, Any]:
    has_full_text = bool(
        retrieval.text and retrieval.source_kind not in {"abstract", "abstract_unavailable"}
    )
    if has_full_text:
        source_kind = "abstract_and_full_text" if abstract else "full_text"
        full_text_status = "cached" if retrieval.cached else "downloaded"
        full_text_source_kind = retrieval.source_kind
        full_text_cached = retrieval.cached
        evidence_cached = retrieval.cached
        evidence_characters = len(abstract) + len(retrieval.text)
    elif retrieval.text or abstract:
        source_kind = "abstract"
        full_text_status = "unavailable" if full_text_requested else "not_requested"
        full_text_source_kind = ""
        full_text_cached = False
        evidence_cached = retrieval.cached
        evidence_characters = len(retrieval.text or abstract)
    else:
        source_kind = "metadata_only"
        full_text_status = "unavailable" if full_text_requested else "not_requested"
        full_text_source_kind = ""
        full_text_cached = False
        evidence_cached = False
        evidence_characters = 0
    return {
        "full_text_status": full_text_status,
        "evidence_kind": source_kind,
        "full_text_source_url": retrieval.source_url,
        "full_text_source_kind": full_text_source_kind,
        "full_text_cached": full_text_cached,
        "evidence_cached": evidence_cached,
        "evidence_cache_path": retrieval.cache_path,
        "download_attempts": retrieval.attempts,
        "evidence_characters": evidence_characters,
    }


def _classification_fields(result: Any) -> dict[str, Any]:
    return {
        "classification": result.classification,
        "confidence": result.confidence,
        "criteria": result.criteria,
        "evidence_summary": result.evidence_summary,
        "evidence_locations": result.evidence_locations,
        "response_id": result.response_id,
        "usage": result.usage,
    }


def _abstract_screen_fields(result: Any) -> dict[str, Any]:
    fields = _classification_fields(result)
    fields["needs_full_text"] = result.needs_full_text
    return fields


def _combined_usage(*results: Any) -> dict[str, int]:
    totals: dict[str, int] = {}
    for result in results:
        for name, value in result.usage.items():
            totals[name] = totals.get(name, 0) + value
    return totals


def _classify_one(
    work: dict[str, Any],
    definition_text: str,
    api_key: str,
    args: argparse.Namespace,
    run_id: str,
    client_local: threading.local,
) -> dict[str, Any]:
    started = time.monotonic()
    record = _base_record(work, run_id)
    cache_dir = None if args.no_cache else args.cache_dir
    abstract_result = save_abstract(
        work,
        str(work.get("abstract") or "").strip(),
        cache_dir,
    )
    abstract = abstract_result.text
    record.update(
        {
            "abstract_cached": abstract_result.cached,
            "abstract_cache_path": abstract_result.cache_path,
            "abstract_characters": len(abstract),
            "full_text_requested": False,
        }
    )
    record.update(
        {
            "full_text_status": "not_requested",
            "evidence_kind": "abstract",
            "full_text_source_url": "",
            "full_text_source_kind": "",
            "full_text_cached": False,
            "evidence_cached": abstract_result.cached,
            "evidence_cache_path": abstract_result.cache_path,
            "download_attempts": [],
            "evidence_characters": len(abstract),
        }
    )

    if not hasattr(client_local, "client"):
        client_local.client = OpenAI(
            api_key=api_key,
            timeout=args.api_timeout,
            max_retries=0,
        )

    try:
        screen = screen_abstract(
            client_local.client,
            work,
            definition_text=definition_text,
            abstract_text=abstract,
            model=args.model,
            reasoning_effort=args.reasoning_effort,
            max_evidence_chars=args.max_evidence_chars,
            retries=args.api_retries,
        )
        record["abstract_screen"] = _abstract_screen_fields(screen)
        result = screen
        total_usage = screen.usage
        full_text_inference = False
        if screen.needs_full_text:
            record["full_text_requested"] = True
            retrieval = retrieve_full_text(
                work,
                cache_dir=cache_dir,
                timeout_seconds=args.full_text_timeout,
                max_download_bytes=args.max_download_mib * 1024**2,
                abstract_text=abstract,
            )
            record.update(_retrieval_fields(retrieval, abstract, True))
            if retrieval.text and retrieval.source_kind not in {
                "abstract",
                "abstract_unavailable",
            }:
                full_text_inference = True
                result = classify_paper(
                    client_local.client,
                    work,
                    definition_text=definition_text,
                    evidence_text=retrieval.text,
                    evidence_kind=record["evidence_kind"],
                    model=args.model,
                    reasoning_effort=args.reasoning_effort,
                    max_evidence_chars=args.max_evidence_chars,
                    retries=args.api_retries,
                    abstract_text=abstract,
                )
                total_usage = _combined_usage(screen, result)
        record["inference_passes"] = 2 if full_text_inference else 1
        record["total_usage"] = total_usage
    except ClassificationError as exc:
        record.update(
            {
                "status": "failed",
                "error": str(exc),
                "model": args.model,
                "reasoning_effort": args.reasoning_effort,
            }
        )
    else:
        record.update({"status": "completed", **_classification_fields(result)})
        record.update(
            {
                "model": args.model,
                "reasoning_effort": args.reasoning_effort,
            }
        )
    record["elapsed_seconds"] = round(time.monotonic() - started, 3)
    record["processed_at_utc"] = utc_now()
    return record


def main() -> int:
    args = parse_args()
    if args.workers > 64:
        raise SystemExit("--workers cannot exceed 64")
    if args.max_evidence_chars < 1000:
        raise SystemExit("--max-evidence-chars must be at least 1000")

    try:
        load_env_file(ENV_PATH)
    except (RuntimeError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not args.select_only and not api_key:
        raise SystemExit(
            f"OPENAI_API_KEY is not set. Put OPENAI_API_KEY=... in {ENV_PATH} "
            "or export it in the environment."
        )

    definition_text = DEFINITION_PATH.read_text(encoding="utf-8")
    refresh_candidates = args.refresh_candidates or args.fresh or args.no_exception
    works: list[dict[str, Any]] | None = None
    if args.candidates_output.is_file() and not refresh_candidates:
        try:
            works = _load_candidates(args.candidates_output)
            print(
                f"Loaded {len(works)} works from candidate snapshot "
                f"{args.candidates_output}.",
                file=sys.stderr,
            )
        except RuntimeError as exc:
            print(f"Warning: {exc}; querying OpenAlex again.", file=sys.stderr)

    if works is None:
        print("Querying OpenAlex for selector works...", file=sys.stderr)
        try:
            works = selected_works(
                selector_ids(),
                EXCEPTION_ID,
                EXCEPTION_TITLE,
                EXCEPTION_AUTHORS,
                EXCEPTION_DOI,
                EXCEPTION_YEAR,
                not args.no_exception,
            )
        except Exception as exc:
            raise SystemExit(f"OpenAlex selector failed: {type(exc).__name__}: {exc}") from exc
        _write_candidates(args.candidates_output, works)
        print(
            f"Saved {len(works)} works to candidate snapshot "
            f"{args.candidates_output}.",
            file=sys.stderr,
        )
    total_selected = len(works)
    if args.limit:
        works = works[: args.limit]
    if args.limit and args.limit < total_selected:
        print(
            f"Selected {total_selected} unique works; limiting this run to {len(works)}.",
            file=sys.stderr,
        )
    else:
        print(f"Selected {len(works)} unique works.", file=sys.stderr)

    if args.select_only:
        print_works(works, args.format)
        return 0

    completed_ids = set() if args.fresh or args.rerun_completed else _load_completed_ids(args.output)
    pending = [
        work
        for work in works
        if normalize_work_id(work.get("openalex_id")) not in completed_ids
    ]
    if not pending:
        print("All selected works already have completed classifications.", file=sys.stderr)
        return 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    mode = "w" if args.fresh else "a"
    run_id = str(uuid.uuid4())
    processed = 0
    failures = 0
    counts = {label: 0 for label in CLASSIFICATIONS}
    client_local = threading.local()
    print(
        f"Classifying {len(pending)} works with {args.model} using {args.workers} workers...",
        file=sys.stderr,
    )
    with args.output.open(mode, encoding="utf-8") as output:
        with ThreadPoolExecutor(max_workers=args.workers) as executor:
            futures = {
                executor.submit(
                    _classify_one,
                    work,
                    definition_text,
                    api_key,
                    args,
                    run_id,
                    client_local,
                ): work
                for work in pending
            }
            for future in as_completed(futures):
                work = futures[future]
                try:
                    record = future.result()
                except Exception as exc:
                    record = _base_record(work, run_id)
                    record.update(
                        {
                            "status": "failed",
                            "error": f"{type(exc).__name__}: {exc}",
                            "processed_at_utc": utc_now(),
                        }
                    )
                output.write(json.dumps(record, ensure_ascii=False) + "\n")
                output.flush()
                processed += 1
                if record.get("status") == "completed":
                    counts[record["classification"]] += 1
                else:
                    failures += 1
                    print(
                        f"\nFailed {work.get('openalex_id', '')}: {record.get('error', 'unknown error')}",
                        file=sys.stderr,
                    )
                print(
                    f"\rProcessed {processed}/{len(pending)} "
                    f"(MPRA={counts['MPRA']}, Not MPRA={counts['Not MPRA']}, "
                    f"failed={failures})",
                    end="",
                    file=sys.stderr,
                    flush=True,
                )
    print(file=sys.stderr)
    print(
        f"Finished: {counts['MPRA']} MPRA, {counts['Not MPRA']} Not MPRA, "
        f"{failures} failed. Results: {args.output}",
        file=sys.stderr,
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

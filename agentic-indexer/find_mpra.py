#!/usr/bin/env python3
"""Find selector candidates and classify them with isolated Codex agents.

The selector is intentionally embedded in this executable. The implementation
is split into focused local modules for OpenAlex selection, package validation,
agent isolation, and resumable status handling. Each candidate receives a
short assay-classification phase and only a clear MPRA receives the longer
package-collection phase. Agent workspaces are private random directories
under /tmp and the final packages are validated before being moved into db/.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
import sys

from openmpra_agent import run_codex_access_probe, validate_agent_runtime
from openmpra_config import (
    CLASSIFICATION_TIMEOUT_SECONDS,
    COLLECTION_TIMEOUT_SECONDS,
    DEFAULT_MAX_AGENT_WORKSPACE_BYTES,
    DEFAULT_MAX_PACKAGE_BYTES,
    DEFAULT_MAX_PACKAGE_FILES,
    DEFAULT_MAX_SINGLE_FILE_BYTES,
    DEFINITION_PATH,
    FORMAT_PATH,
    MAX_AGENTS,
    PROMPT_PATH,
    SELECTOR_CACHE_PATH,
    USAGE_PAUSE_EXIT_CODE,
    USAGE_RESUMED_EXIT_CODE,
)
from openmpra_selector import deduplicate_publications, print_works, selected_works
from openmpra_status import (
    clear_usage_pause_state,
    evaluate_new_works,
    write_usage_pause_state,
)
from openmpra_utils import normalize_work_id


# Current OpenMPRA selector: nine core citation anchors. DS0135 is an
# explicit inclusion exception because it is a relevant early assay paper
# included directly rather than through the citation graph.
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

    core_ids = [normalize_work_id(work_id) for work_id in CORE_SELECTOR]
    if len(core_ids) != len(set(core_ids)):
        raise ValueError("The embedded core selector contains duplicate OpenAlex IDs")
    return core_ids


def positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be an integer") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return parsed


def positive_float(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a number") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return parsed


def load_selector_cache(include_exception: bool) -> list[dict[str, object]] | None:
    """Load a validated selector result so retries do not re-hit OpenAlex."""

    if not SELECTOR_CACHE_PATH.is_file():
        return None
    try:
        payload = json.loads(SELECTOR_CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    if payload.get("cache_version") not in {1, 2}:
        return None
    if payload.get("include_exception") is not include_exception:
        return None
    if payload.get("core_selector") != list(CORE_SELECTOR):
        return None
    works = payload.get("works")
    if not isinstance(works, list):
        return None
    if any(
        not isinstance(work, dict) or not normalize_work_id(work.get("openalex_id"))
        for work in works
    ):
        return None
    # Older runtime caches were seeded from raw OpenAlex attempts and could
    # contain supplementary-file records.  Normalize them before they reach
    # the agent scheduler so a stale cache cannot recreate those duplicates.
    return deduplicate_publications(works)


def save_selector_cache(works: list[dict[str, object]], include_exception: bool) -> None:
    """Atomically save selector results; a cache failure must not lose a run."""

    payload = {
        "cache_version": 2,
        "cached_at_utc": datetime.now(timezone.utc).isoformat(),
        "include_exception": include_exception,
        "core_selector": list(CORE_SELECTOR),
        "works": works,
    }
    temporary_path = SELECTOR_CACHE_PATH.with_name(
        f".{SELECTOR_CACHE_PATH.name}.{os.getpid()}.tmp"
    )
    try:
        SELECTOR_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with temporary_path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary_path.replace(SELECTOR_CACHE_PATH)
    except OSError as exc:
        print(f"Warning: could not save selector cache: {exc}", file=sys.stderr)
        temporary_path.unlink(missing_ok=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--no-exception",
        action="store_true",
        help="omit the explicit DS0135 inclusion exception",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="selected-work output format (default: text)",
    )
    parser.add_argument(
        "--workers",
        type=positive_int,
        default=MAX_AGENTS,
        help=f"parallel Codex agents, from 1 to {MAX_AGENTS} (default: {MAX_AGENTS})",
    )
    parser.add_argument(
        "--classification-timeout",
        type=positive_int,
        default=CLASSIFICATION_TIMEOUT_SECONDS,
        metavar="SECONDS",
        help=(
            "maximum time for the assay-classification phase "
            f"(default: {CLASSIFICATION_TIMEOUT_SECONDS} seconds)"
        ),
    )
    parser.add_argument(
        "--collection-timeout",
        type=positive_int,
        default=COLLECTION_TIMEOUT_SECONDS,
        metavar="SECONDS",
        help=(
            "maximum overall time for MPRA package collection, including repairs "
            f"(default: {COLLECTION_TIMEOUT_SECONDS} seconds)"
        ),
    )
    parser.add_argument(
        "--max-package-gib",
        type=positive_float,
        default=DEFAULT_MAX_PACKAGE_BYTES / 1024**3,
        metavar="GIB",
        help="maximum final package size (default: 1 GiB)",
    )
    parser.add_argument(
        "--max-file-mib",
        type=positive_float,
        default=DEFAULT_MAX_SINGLE_FILE_BYTES / 1024**2,
        metavar="MIB",
        help="maximum size of one package file (default: 512 MiB)",
    )
    parser.add_argument(
        "--max-package-files",
        type=positive_int,
        default=DEFAULT_MAX_PACKAGE_FILES,
        metavar="COUNT",
        help=f"maximum files in one package (default: {DEFAULT_MAX_PACKAGE_FILES})",
    )
    parser.add_argument(
        "--max-agent-workspace-gib",
        type=positive_float,
        default=DEFAULT_MAX_AGENT_WORKSPACE_BYTES / 1024**3,
        metavar="GIB",
        help="maximum temporary workspace per agent (default: 2 GiB)",
    )
    parser.add_argument(
        "--retry-unavailable",
        action="store_true",
        help=(
            "retry prior Uncertain or MPRA package-incomplete outcomes; failed "
            "and timed-out attempts are always retried"
        ),
    )
    parser.add_argument(
        "--refresh-selector",
        action="store_true",
        help="ignore the local OpenAlex selector cache and enumerate it again",
    )
    parser.add_argument(
        "--usage-probe",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    return parser.parse_args()


def run_usage_probe(timeout_seconds: int) -> int:
    """Check Codex access cheaply before allowing the full queue to resume."""

    try:
        result = run_codex_access_probe(timeout_seconds=timeout_seconds)
    except Exception as exc:  # Keep the supervisor alive across probe faults.
        write_usage_pause_state(
            {
                "pause_reason": "probe_failed",
                "error": f"Codex access probe failed: {type(exc).__name__}: {exc}",
            }
        )
        print(
            "Codex access probe failed; leaving the queue paused for a retry.",
            file=sys.stderr,
        )
        return USAGE_PAUSE_EXIT_CODE

    pause_reason = result.get("pause_reason")
    if pause_reason:
        write_usage_pause_state(
            {
                "pause_reason": pause_reason,
                "usage_resume_at_utc": result.get("usage_resume_at_utc"),
                "error": (
                    "Codex account usage limit reported by the access probe"
                    if pause_reason == "account_usage"
                    else "Codex request rate limit reported by the access probe"
                ),
            }
        )
        print(
            "Codex access probe reports a temporary limit; keeping the queue paused.",
            file=sys.stderr,
        )
        return USAGE_PAUSE_EXIT_CODE

    if result.get("timed_out") or result.get("returncode") not in {0, None}:
        write_usage_pause_state(
            {
                "pause_reason": "probe_failed",
                "error": (
                    "Codex access probe did not complete successfully "
                    f"(returncode={result.get('returncode')}, "
                    f"timed_out={result.get('timed_out')})"
                ),
            }
        )
        print(
            "Codex access probe did not complete; leaving the queue paused.",
            file=sys.stderr,
        )
        return USAGE_PAUSE_EXIT_CODE

    clear_usage_pause_state()
    print("Codex access probe succeeded; resuming the full queue.", file=sys.stderr)
    return USAGE_RESUMED_EXIT_CODE


def main() -> int:
    args = parse_args()
    if args.workers > MAX_AGENTS:
        raise SystemExit(f"--workers cannot exceed the maximum of {MAX_AGENTS}")

    max_package_bytes = int(args.max_package_gib * 1024**3)
    max_single_file_bytes = int(args.max_file_mib * 1024**2)
    max_agent_workspace_bytes = int(args.max_agent_workspace_gib * 1024**3)
    if (
        max_package_bytes <= 0
        or max_single_file_bytes <= 0
        or max_agent_workspace_bytes <= 0
    ):
        raise SystemExit("Storage limits must be greater than zero")
    if max_single_file_bytes > max_package_bytes:
        raise SystemExit("--max-file-mib cannot exceed --max-package-gib")
    if max_package_bytes > max_agent_workspace_bytes:
        raise SystemExit("--max-package-gib cannot exceed --max-agent-workspace-gib")

    validate_agent_runtime()
    prompt_template = PROMPT_PATH.read_text(encoding="utf-8")
    definition_text = DEFINITION_PATH.read_text(encoding="utf-8")
    format_text = FORMAT_PATH.read_text(encoding="utf-8")

    core_ids = selector_ids()
    include_exception = not args.no_exception
    works = None if args.refresh_selector else load_selector_cache(include_exception)
    if works is not None:
        print(
            f"Loaded {len(works)} selector works from {SELECTOR_CACHE_PATH}.",
            file=sys.stderr,
        )
        # Rewrite a legacy or unsanitized cache atomically after normalization.
        save_selector_cache(works, include_exception)
    else:
        print("Querying OpenAlex for selector works...", file=sys.stderr)
        works = selected_works(
            core_ids,
            EXCEPTION_ID,
            EXCEPTION_TITLE,
            EXCEPTION_AUTHORS,
            EXCEPTION_DOI,
            EXCEPTION_YEAR,
            include_exception,
        )
        save_selector_cache(works, include_exception)

    if args.usage_probe:
        return run_usage_probe(min(args.classification_timeout, 120))

    print_works(works, args.format)
    print(f"Selected {len(works)} unique works.", file=sys.stderr)
    processed, _, failures, paused = evaluate_new_works(
        works,
        prompt_template,
        definition_text,
        format_text,
        args.workers,
        args.classification_timeout,
        args.collection_timeout,
        max_package_bytes,
        max_single_file_bytes,
        args.max_package_files,
        max_agent_workspace_bytes,
        args.retry_unavailable,
    )
    if paused:
        sys.stderr.write(
            "Codex access is paused; no more agents will be started until the "
            "recorded retry probe succeeds.\n"
        )
        return USAGE_PAUSE_EXIT_CODE
    if failures:
        sys.stderr.write("Run completed with errors; see results.jsonl for details.\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

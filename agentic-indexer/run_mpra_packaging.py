#!/usr/bin/env python3
"""Run one isolated Codex packaging task at a time for each MPRA classification."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Iterator

from openmpra_utils import load_env_file, normalize_work_id, utc_now


REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
CLASSIFICATIONS_PATH = REPOSITORY_ROOT / "agentic-indexer" / "classifications.jsonl"
PROMPT_PATH = REPOSITORY_ROOT / "agentic-indexer" / "mpra_packaging_prompt.txt"
DEFAULT_WORKSPACE = REPOSITORY_ROOT / "agentic-workspace"
MODEL = "gpt-5.6-luna"
REASONING_EFFORT = "max"
STATE_VERSION = 1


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
        "--classifications",
        type=Path,
        default=CLASSIFICATIONS_PATH,
        help=f"completed classification JSONL (default: {CLASSIFICATIONS_PATH})",
    )
    parser.add_argument(
        "--workspace",
        type=Path,
        default=DEFAULT_WORKSPACE,
        help=f"Codex workspace root (default: {DEFAULT_WORKSPACE})",
    )
    parser.add_argument(
        "--codex-bin",
        default="codex",
        help="Codex executable (default: codex)",
    )
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help=(
            "retry prior failed records, removing their old state and "
            "transcript files first"
        ),
    )
    parser.add_argument(
        "--retry-completed",
        action="store_true",
        help="explicitly rerun prior completed records (useful after changing the runner)",
    )
    parser.add_argument(
        "--limit",
        type=positive_int,
        help="process only the first N MPRA records after reading the JSONL",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="report the queue without creating files or launching Codex",
    )
    return parser.parse_args()


def load_prompt_template(path: Path) -> str:
    try:
        template = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise RuntimeError(f"could not read packaging prompt {path}: {exc}") from exc
    if "{{PAPER_TITLE}}" not in template:
        raise RuntimeError(f"packaging prompt {path} has no PAPER_TITLE placeholder")
    return template


def build_prompt(template: str, title: str) -> str:
    clean_title = re.sub(r"\s+", " ", str(title or "")).strip()
    if not clean_title:
        raise ValueError("cannot build a packaging prompt without a paper title")
    clean_title = clean_title.replace('"', r"\"")
    return template.replace("{{PAPER_TITLE}}", clean_title)


def load_mpra_records(path: Path) -> list[dict[str, Any]]:
    """Load the latest record for each work and retain completed MPRA calls."""

    if not path.is_file():
        raise RuntimeError(f"classification file does not exist: {path}")

    latest: dict[str, dict[str, Any]] = {}
    invalid_lines = 0
    for line_number, raw_line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not raw_line.strip():
            continue
        try:
            record = json.loads(raw_line)
        except json.JSONDecodeError:
            invalid_lines += 1
            print(
                f"Warning: ignoring invalid JSON on line {line_number} of {path}",
                file=sys.stderr,
            )
            continue
        if not isinstance(record, dict):
            continue
        work_id = normalize_work_id(record.get("openalex_id"))
        if work_id:
            latest[work_id] = record

    records: list[dict[str, Any]] = []
    for work_id, record in latest.items():
        if record.get("status") != "completed":
            continue
        if record.get("classification") != "MPRA":
            continue
        title = str(record.get("title") or "").strip()
        if not title:
            print(
                f"Warning: skipping {work_id} because its title is empty",
                file=sys.stderr,
            )
            continue
        prepared = dict(record)
        prepared["openalex_id"] = work_id
        records.append(prepared)

    if invalid_lines:
        print(
            f"Warning: ignored {invalid_lines} malformed classification lines",
            file=sys.stderr,
        )
    return records


def new_state() -> dict[str, Any]:
    timestamp = utc_now()
    return {
        "state_version": STATE_VERSION,
        "created_at_utc": timestamp,
        "updated_at_utc": timestamp,
        "items": {},
    }


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return new_state()
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"could not read runner state {path}: {exc}") from exc
    if not isinstance(state, dict) or not isinstance(state.get("items"), dict):
        raise RuntimeError(f"runner state {path} is not a valid state object")
    return state


def save_state(path: Path, state: dict[str, Any]) -> None:
    """Atomically persist orchestration state outside the agent-owned db."""

    path.parent.mkdir(parents=True, exist_ok=True)
    state["updated_at_utc"] = utc_now()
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
            json.dump(state, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary_path.replace(path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except FileNotFoundError:
                pass


@contextmanager
def single_runner_lock(path: Path) -> Iterator[None]:
    """Prevent two runner processes from launching Codex concurrently."""

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError(
                f"another packaging runner already holds {path}"
            ) from exc
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def output_paths(
    output_dir: Path, work_id: str, attempt: int
) -> tuple[Path, Path, Path, int]:
    """Choose non-overwriting transcript paths for one Codex attempt."""

    safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", work_id) or "unknown-work"
    current_attempt = attempt
    while True:
        stem = f"{safe_id}.attempt-{current_attempt:03d}"
        final_path = output_dir / f"{stem}.txt"
        stdout_path = output_dir / f"{stem}.stdout.txt"
        stderr_path = output_dir / f"{stem}.stderr.txt"
        if not any(path.exists() for path in (final_path, stdout_path, stderr_path)):
            return final_path, stdout_path, stderr_path, current_attempt
        current_attempt += 1


def attempt_files(output_dir: Path, work_id: str) -> list[Path]:
    """Return transcript files belonging only to one work ID."""

    safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", work_id) or "unknown-work"
    return sorted(output_dir.glob(f"{safe_id}.attempt-*.txt"))


def transcript_stem(relative_path: str | None) -> str | None:
    """Extract an attempt stem from a state path, if it is a transcript path."""

    if not relative_path:
        return None
    name = Path(relative_path).name
    match = re.fullmatch(r"(.+\.attempt-[0-9]+)(?:\.stdout|\.stderr)?\.txt", name)
    return match.group(1) if match else None


def remove_attempt_files(
    output_dir: Path,
    work_id: str,
    keep_stem: str | None = None,
) -> int:
    """Delete old transcript files for one work, optionally retaining one attempt."""

    removed = 0
    for path in attempt_files(output_dir, work_id):
        if keep_stem and path.name.startswith(f"{keep_stem}."):
            continue
        try:
            path.unlink()
        except FileNotFoundError:
            continue
        removed += 1
    return removed


def remove_unfinalized_studies(db_path: Path, *, dry_run: bool = False) -> list[Path]:
    """Remove direct study directories that do not contain ``finalized``.

    The marker is a cleanup boundary only; it is not used to decide whether a
    Codex task completed. Symlinks are ignored so cleanup cannot follow one
    outside the agent workspace.
    """

    if not db_path.is_dir() or db_path.is_symlink():
        return []

    removed: list[Path] = []
    for study_path in sorted(db_path.iterdir()):
        if not study_path.is_dir() or study_path.is_symlink():
            continue
        if (study_path / "finalized").is_file():
            continue
        removed.append(study_path)
        if not dry_run:
            shutil.rmtree(study_path)
    return removed


def clean_retry_history(state: dict[str, Any], output_dir: Path) -> tuple[int, int]:
    """Remove failed history and old attempts before a deliberate retry.

    A prior false infrastructure classification can leave a zero-exit task in
    ``failed`` state. Since process exit is the completion signal, repair that
    state to ``completed`` and retain its latest result bundle. Every other
    record is reset to clean ``pending`` state and all of its old transcript
    files are removed. This also handles records that an interrupted retry
    already changed from ``failed`` to ``pending``. Older attempts for already
    completed records are removed as well.
    """

    items = state.setdefault("items", {})
    removed_files = 0
    removed_failed_records = 0
    for work_id, item in list(items.items()):
        if not isinstance(item, dict):
            continue

        if item.get("status") == "failed":
            if item.get("last_returncode") == 0:
                item.update(
                    {
                        "status": "completed",
                        "last_error": None,
                        "completed_at_utc": item.get("completed_at_utc") or utc_now(),
                        "updated_at_utc": utc_now(),
                    }
                )
            else:
                removed_files += remove_attempt_files(output_dir, work_id)
                item.update(
                    {
                        "status": "pending",
                        "attempts": 0,
                        "last_returncode": None,
                        "last_error": None,
                        "last_output_path": None,
                        "last_stdout_path": None,
                        "last_stderr_path": None,
                        "updated_at_utc": utc_now(),
                    }
                )
                for key in (
                    "completed_at_utc",
                    "last_elapsed_seconds",
                    "last_output_characters",
                ):
                    item.pop(key, None)
                removed_failed_records += 1
                continue

        if item.get("status") == "completed":
            keep_stem = transcript_stem(item.get("last_output_path"))
            removed_files += remove_attempt_files(output_dir, work_id, keep_stem)
        else:
            # An earlier interrupted retry may have already changed a failed
            # record to pending/running while leaving its old transcripts and
            # attempt metadata behind. A deliberate retry starts that record
            # cleanly so stale failures cannot accumulate indefinitely.
            removed_files += remove_attempt_files(output_dir, work_id)
            item.update(
                {
                    "status": "pending",
                    "attempts": 0,
                    "last_returncode": None,
                    "last_error": None,
                    "last_output_path": None,
                    "last_stdout_path": None,
                    "last_stderr_path": None,
                    "updated_at_utc": utc_now(),
                }
            )
            for key in (
                "completed_at_utc",
                "last_elapsed_seconds",
                "last_output_characters",
            ):
                item.pop(key, None)

    return removed_failed_records, removed_files


def codex_command(
    *,
    codex_bin: str,
    workspace: Path,
    final_output_path: Path,
) -> list[str]:
    """Build a Codex command with workspace-only writable mounts when available."""

    arguments = [
        "exec",
        "--ephemeral",
        "--skip-git-repo-check",
        "--cd",
        str(workspace),
        "--sandbox",
        # The outer bubblewrap namespace below is the real write boundary.
        # Running Codex's own shell tools without a second nested sandbox
        # avoids the mount-lock failure that occurs in this environment.
        "danger-full-access",
        "--model",
        MODEL,
        "--config",
        f'model_reasoning_effort="{REASONING_EFFORT}"',
        "--config",
        'approval_policy="never"',
        "--output-last-message",
        str(final_output_path),
        "-",
    ]

    bwrap_bin = shutil.which("bwrap")
    resolved_codex = Path(shutil.which(codex_bin) or codex_bin).resolve()
    host_codex_home = Path(
        os.environ.get("CODEX_HOME") or (Path.home() / ".codex")
    ).resolve()
    if not bwrap_bin or not host_codex_home.is_dir():
        return [str(resolved_codex), *arguments]

    runtime_codex_home = workspace / ".codex-home"
    runtime_codex_home.mkdir(parents=True, exist_ok=True)
    command = [
        bwrap_bin,
        "--die-with-parent",
        "--ro-bind",
        "/",
        "/",
        "--bind",
        str(workspace),
        str(workspace),
        "--bind",
        "/tmp",
        "/tmp",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
    ]

    executable = resolved_codex
    try:
        relative_to_codex_home = resolved_codex.relative_to(host_codex_home)
    except ValueError:
        relative_to_codex_home = None
    if relative_to_codex_home is not None:
        release_root = resolved_codex.parent.parent
        sandbox_release_root = workspace / ".codex-release"
        sandbox_release_root.mkdir(parents=True, exist_ok=True)
        release_relative = resolved_codex.relative_to(release_root)
        command.extend(
            [
                "--ro-bind",
                str(release_root),
                str(sandbox_release_root),
                "--bind",
                str(runtime_codex_home),
                str(host_codex_home),
            ]
        )
        executable = sandbox_release_root / release_relative
    else:
        if not resolved_codex.is_file():
            return [str(resolved_codex), *arguments]
        command.extend(
            [
                "--bind",
                str(runtime_codex_home),
                str(host_codex_home),
            ]
        )

    # Codex's account login is stored in the user's auth.json. Keep the
    # runtime home writable inside the workspace, but make only the existing
    # credential/config files available to the child as read-only mounts. This
    # avoids copying or exposing credentials in the agent-owned study db.
    for filename in ("auth.json", "config.toml"):
        host_file = host_codex_home / filename
        if not host_file.is_file():
            continue
        runtime_file = runtime_codex_home / filename
        runtime_file.touch(exist_ok=True)
        command.extend(
            [
                "--ro-bind",
                str(host_file),
                str(host_file),
            ]
        )

    command.extend(["--chdir", str(workspace), str(executable), *arguments])
    return command


def invoke_codex(
    *,
    workspace: Path,
    output_dir: Path,
    work_id: str,
    title: str,
    attempt: int,
    codex_bin: str,
    prompt_template: str,
) -> dict[str, Any]:
    """Run one Codex task inside the outer workspace-only write boundary."""

    output_dir.mkdir(parents=True, exist_ok=True)
    final_path, stdout_path, stderr_path, actual_attempt = output_paths(
        output_dir, work_id, attempt
    )
    prompt = build_prompt(prompt_template, title)
    command = codex_command(
        codex_bin=codex_bin,
        workspace=workspace,
        final_output_path=final_path,
    )
    codex_env = os.environ.copy()
    # Keep Codex's SQLite runtime state within the requested workspace while
    # leaving the agent-owned study database untouched.
    codex_env["CODEX_SQLITE_HOME"] = str(workspace / ".codex-sqlite")
    started = time.monotonic()
    print(
        f"Starting {work_id} (attempt {actual_attempt}) "
        f"with {MODEL}/{REASONING_EFFORT}...",
        flush=True,
    )
    try:
        completed = subprocess.run(
            command,
            cwd=workspace,
            env=codex_env,
            input=prompt,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        returncode: int | None = completed.returncode
        stdout = completed.stdout or ""
        stderr = completed.stderr or ""
        error = None
    except OSError as exc:
        returncode = None
        stdout = ""
        stderr = ""
        error = f"{type(exc).__name__}: {exc}"

    stdout_path.write_text(stdout, encoding="utf-8")
    stderr_path.write_text(stderr, encoding="utf-8")
    if final_path.is_file():
        final_text = final_path.read_text(encoding="utf-8", errors="replace")
    else:
        final_text = ""
    if not final_text.strip() and stdout.strip():
        final_text = stdout
        final_path.write_text(final_text, encoding="utf-8")
    elif not final_path.is_file():
        # Keep a durable per-attempt result file even if Codex failed before
        # emitting a final message.
        final_path.write_text(final_text, encoding="utf-8")

    return {
        "attempt": actual_attempt,
        "returncode": returncode,
        "error": error,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "final_output_path": str(final_path.relative_to(workspace)),
        "stdout_path": str(stdout_path.relative_to(workspace)),
        "stderr_path": str(stderr_path.relative_to(workspace)),
        "final_output_characters": len(final_text),
    }


def default_item(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "openalex_id": record["openalex_id"],
        "title": record["title"],
        "status": "pending",
        "attempts": 0,
        "last_returncode": None,
        "last_error": None,
        "last_output_path": None,
        "updated_at_utc": utc_now(),
    }


def prepare_state(
    state: dict[str, Any],
    records: list[dict[str, Any]],
    retry_failed: bool,
    retry_completed: bool,
) -> None:
    items = state.setdefault("items", {})
    for record in records:
        work_id = record["openalex_id"]
        item = items.get(work_id)
        if not isinstance(item, dict):
            item = default_item(record)
            items[work_id] = item
        item["openalex_id"] = work_id
        item["title"] = record["title"]
        if item.get("status") == "running":
            item["status"] = "pending"
            item["last_error"] = "Recovered an interrupted runner invocation."
        if retry_failed and item.get("status") == "failed":
            item["status"] = "pending"
            item["attempts"] = 0
            item["last_error"] = None
        if retry_completed and item.get("status") == "completed":
            item["status"] = "pending"
            item["attempts"] = 0
            item["last_error"] = None
            item.pop("completed_at_utc", None)
        item["updated_at_utc"] = utc_now()


def process_record(
    *,
    record: dict[str, Any],
    state: dict[str, Any],
    state_path: Path,
    workspace: Path,
    output_dir: Path,
    prompt_template: str,
    args: argparse.Namespace,
) -> str:
    work_id = record["openalex_id"]
    title = record["title"]
    item = state["items"][work_id]

    status = item.get("status")
    if status == "completed":
        print(f"Skipping {work_id}: Codex already completed this task.")
        return "completed"
    if status == "failed":
        print(
            f"Skipping {work_id}: prior Codex attempt failed; "
            "use --retry-failed on a later run.",
            flush=True,
        )
        return "failed"

    # Exactly one invocation is allowed for a record during one runner run.
    # A nonzero result is persisted and the queue moves to the next record.
    attempt = int(item.get("attempts") or 0) + 1
    item.update(
        {
            "status": "running",
            "attempts": attempt,
            "updated_at_utc": utc_now(),
        }
    )
    save_state(state_path, state)

    result = invoke_codex(
        workspace=workspace,
        output_dir=output_dir,
        work_id=work_id,
        title=title,
        attempt=attempt,
        codex_bin=args.codex_bin,
        prompt_template=prompt_template,
    )
    item["last_returncode"] = result["returncode"]
    item["last_output_path"] = result["final_output_path"]
    item["last_stdout_path"] = result["stdout_path"]
    item["last_stderr_path"] = result["stderr_path"]
    item["last_elapsed_seconds"] = result["elapsed_seconds"]
    item["last_output_characters"] = result["final_output_characters"]

    if result["returncode"] == 0:
        # Process exit is the completion signal. The finalized marker is used
        # only by start-of-run cleanup, never to classify task completion.
        item.update(
            {
                "status": "completed",
                "last_error": None,
                "completed_at_utc": utc_now(),
                "updated_at_utc": utc_now(),
            }
        )
        save_state(state_path, state)
        print(
            f"DONE {work_id}: Codex exited successfully "
            f"({result['elapsed_seconds']}s); output saved to "
            f"{result['final_output_path']}",
            flush=True,
        )
        return "completed"

    item.update(
        {
            "status": "failed",
            "last_error": result["error"]
            or f"Codex exited with return code {result['returncode']}.",
            "updated_at_utc": utc_now(),
        }
    )
    save_state(state_path, state)
    print(
        f"FAILED {work_id}: {item['last_error']} "
        "(saved for a later run; no in-run retry)",
        flush=True,
    )
    return "failed"


def main() -> int:
    args = parse_args()
    classifications_path = args.classifications.resolve()
    workspace = args.workspace.resolve()
    prompt_path = PROMPT_PATH.resolve()
    db_path = workspace / "db"
    state_path = workspace / "packaging_state.json"
    lock_path = workspace / "packaging.lock"
    output_dir = workspace / "codex_outputs"

    try:
        records = load_mpra_records(classifications_path)
        prompt_template = load_prompt_template(prompt_path)
    except (OSError, RuntimeError, UnicodeError) as exc:
        raise SystemExit(str(exc)) from exc
    if args.limit:
        records = records[: args.limit]

    print(f"Loaded {len(records)} completed MPRA records from {classifications_path}.")
    if args.dry_run:
        unfinalized = remove_unfinalized_studies(db_path, dry_run=True)
        if unfinalized:
            print(
                "Would remove unfinalized study directories: "
                + ", ".join(str(path) for path in unfinalized)
            )
        for index, record in enumerate(records, start=1):
            print(f"{index:04d} {record['openalex_id']} {record['title']}")
        return 0

    # The agent owns study contents, but each actual run removes abandoned
    # study directories before launching any new agent. A finalized study is
    # never removed by this cleanup.
    workspace.mkdir(parents=True, exist_ok=True)
    try:
        load_env_file(REPOSITORY_ROOT / ".env")
    except (RuntimeError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        print(
            "Warning: OPENAI_API_KEY is not set; Codex may rely on its own login.",
            file=sys.stderr,
        )

    try:
        with single_runner_lock(lock_path):
            removed_studies = remove_unfinalized_studies(db_path)
            if removed_studies:
                print(
                    "Removed unfinalized study directories: "
                    + ", ".join(str(path) for path in removed_studies),
                    flush=True,
                )
            state = load_state(state_path)
            if args.retry_failed:
                removed_records, removed_files = clean_retry_history(
                    state, output_dir
                )
                if removed_records or removed_files:
                    print(
                        "Cleaned retry history: "
                        f"removed {removed_records} failed state records and "
                        f"{removed_files} old transcript files.",
                        flush=True,
                    )
            prepare_state(
                state,
                records,
                args.retry_failed,
                args.retry_completed,
            )
            save_state(state_path, state)

            counts = {"completed": 0, "failed": 0}
            for record in records:
                outcome = process_record(
                    record=record,
                    state=state,
                    state_path=state_path,
                    workspace=workspace,
                    output_dir=output_dir,
                    prompt_template=prompt_template,
                    args=args,
                )
                counts[outcome] = counts.get(outcome, 0) + 1
            print(
                f"Packaging runner finished: {counts['completed']} completed, "
                f"{counts['failed']} failed.",
                flush=True,
            )
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

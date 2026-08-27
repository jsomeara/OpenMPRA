"""Isolated Codex execution and two-phase study acquisition."""

from __future__ import annotations

import atexit
import os
import signal
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from openmpra_config import (
    CODEX_AUTH_PATH,
    CODEX_MODEL,
    CODEX_REASONING_EFFORT,
    CODEX_START_SPACING_SECONDS,
    HOST_HOME,
    MAX_PACKAGE_REPAIR_ATTEMPTS,
    PROJECT_ROOT,
    ATTEMPT_RECORD_TYPE,
)
from openmpra_package import handoff_study_package, validate_study_package
from openmpra_utils import (
    directory_size_bytes,
    extract_label,
    format_bytes,
    normalize_work_id,
    openmpra_id_for_work,
    process_text,
    codex_pause_reason,
    subprocess_diagnostic,
    utc_now,
    usage_resume_at_utc,
)


_ACTIVE_AGENT_DIRS: set[Path] = set()
_ACTIVE_AGENT_DIRS_LOCK = threading.Lock()
_CODEX_START_LOCK = threading.Lock()
_NEXT_CODEX_START = 0.0


def wait_for_codex_start_slot() -> None:
    """Stagger request starts while retaining the configured worker ceiling."""

    global _NEXT_CODEX_START
    with _CODEX_START_LOCK:
        now = time.monotonic()
        scheduled = max(now, _NEXT_CODEX_START)
        _NEXT_CODEX_START = scheduled + CODEX_START_SPACING_SECONDS
    delay = scheduled - now
    if delay > 0:
        time.sleep(delay)


def render_agent_prompt(
    prompt_template: str,
    definition_text: str,
    format_text: str,
    work: dict[str, Any],
    agent_dir: Path,
) -> str:
    """Fill the prompt and append hidden project instructions as text."""

    authors = ", ".join(str(author) for author in work.get("authors") or [])
    authors = authors or "Not available"
    openmpra_id = openmpra_id_for_work(work)
    replacements = {
        "{{OPENMPRA_ID}}": openmpra_id,
        "{{TMP_WORKSPACE}}": str(agent_dir),
        "{{PACKAGE_DIR}}": str(agent_dir / openmpra_id),
        "{{TITLE}}": str(work.get("title") or "Not available"),
        "{{AUTHORS}}": authors,
        "{{DOI}}": str(work.get("doi") or "Not available"),
    }
    rendered = prompt_template
    for token, value in replacements.items():
        rendered = rendered.replace(token, value)

    embedded_format = (
        "\n\n--- BEGIN EMBEDDED FORMAT.md ---\n"
        "The sandbox does not contain the project files, so you cannot read "
        "FORMAT.md directly. Use the complete text below as the authoritative "
        "package specification.\n\n"
        f"{format_text.rstrip()}\n"
        "--- END EMBEDDED FORMAT.md ---\n"
    )
    embedded_definition = (
        "\n\n--- BEGIN EMBEDDED MPRA_DEFINITION.md ---\n"
        "The sandbox does not contain the project files, so you cannot read "
        "MPRA_DEFINITION.md directly. Use the complete text below as the "
        "authoritative definition for this evaluation.\n\n"
        f"{definition_text.rstrip()}\n"
        "--- END EMBEDDED MPRA_DEFINITION.md ---\n"
    )
    return rendered.rstrip() + embedded_format + embedded_definition


def create_agent_workspace() -> Path:
    """Create a private, mode-700 workspace under /tmp."""

    for _ in range(20):
        path = Path("/tmp") / str(uuid.uuid4())
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            continue
        with _ACTIVE_AGENT_DIRS_LOCK:
            _ACTIVE_AGENT_DIRS.add(path)
        return path
    raise RuntimeError("Could not create a unique agent workspace in /tmp")


def remove_agent_workspace(path: Path) -> None:
    """Remove exactly one workspace created by this process."""

    with _ACTIVE_AGENT_DIRS_LOCK:
        _ACTIVE_AGENT_DIRS.discard(path)
    if path.parent == Path("/tmp"):
        shutil.rmtree(path, ignore_errors=True)


def cleanup_active_agent_workspaces() -> None:
    with _ACTIVE_AGENT_DIRS_LOCK:
        paths = list(_ACTIVE_AGENT_DIRS)
        _ACTIVE_AGENT_DIRS.clear()
    for path in paths:
        if path.parent == Path("/tmp"):
            shutil.rmtree(path, ignore_errors=True)


def discard_path(path: Path) -> None:
    """Remove an agent-created path without following a symlink."""

    if path.is_symlink() or path.is_file():
        try:
            path.unlink()
        except OSError:
            pass
    elif path.is_dir():
        shutil.rmtree(path, ignore_errors=True)


atexit.register(cleanup_active_agent_workspaces)


def validate_agent_runtime() -> None:
    """Fail early if the isolation/runtime tools are unavailable."""

    missing = [name for name in ("codex", "bwrap") if shutil.which(name) is None]
    if missing:
        raise RuntimeError(
            "Required command(s) not found: " + ", ".join(missing) + ". "
            "Codex agents cannot be started safely without them."
        )
    if not CODEX_AUTH_PATH.is_file() and not os.environ.get("OPENAI_API_KEY"):
        raise RuntimeError(
            f"No Codex credentials found at {CODEX_AUTH_PATH} and OPENAI_API_KEY is not set."
        )


def prepare_agent_runtime(agent_dir: Path) -> tuple[Path, Path, Path | None]:
    """Create the per-agent HOME/CODEX_HOME and an auth bind target."""

    home_dir = agent_dir / "home"
    codex_home_dir = agent_dir / "codex-home"
    codex_runtime_dir = agent_dir / "codex-runtime"
    home_dir.mkdir(mode=0o700)
    codex_home_dir.mkdir(mode=0o700)
    codex_runtime_dir.mkdir(mode=0o700)

    auth_target: Path | None = None
    if CODEX_AUTH_PATH.is_file():
        auth_target = codex_home_dir / "auth.json"
        auth_target.touch(mode=0o600)
    return home_dir, codex_home_dir, auth_target


def build_agent_command(
    agent_dir: Path,
    response_path: Path,
    *,
    reasoning_effort: str = CODEX_REASONING_EFFORT,
    web_search: str = "live",
) -> list[str]:
    """Build the bwrap + Codex command for one isolated agent."""

    prepare_agent_runtime(agent_dir)
    codex_path = shutil.which("codex")
    bwrap_path = shutil.which("bwrap")
    if codex_path is None or bwrap_path is None:
        raise RuntimeError("Both codex and bwrap are required to start an agent")

    codex_real_path = Path(codex_path).resolve()
    codex_package_root = codex_real_path.parent.parent
    codex_inside_path = agent_dir / "codex-runtime" / "bin" / codex_real_path.name
    home_dir = agent_dir / "home"
    codex_home_dir = agent_dir / "codex-home"
    auth_target = codex_home_dir / "auth.json"

    codex_command = [
        str(codex_inside_path),
        "exec",
        "--ignore-user-config",
        "--model",
        CODEX_MODEL,
        "-c",
        f'model_reasoning_effort="{reasoning_effort}"',
        "-c",
        f'web_search="{web_search}"',
        "-c",
        'approval_policy="never"',
        # The outer bubblewrap sandbox is the security boundary. The nested
        # Codex workspace-write sandbox treats host-backed directories under
        # /tmp as read-only, so bypass only that inner sandbox here.
        "--dangerously-bypass-approvals-and-sandbox",
        "--cd",
        str(agent_dir),
        "--skip-git-repo-check",
        "--ephemeral",
        "--color",
        "never",
        "--output-last-message",
        str(response_path),
        "-",
    ]

    # The system root is visible read-only so ordinary executables remain
    # usable. The user's home directory is replaced by a read-only empty
    # tmpfs, hiding the project tree and host Codex state. The agent directory
    # is the only host-backed writable location.
    command = [
        bwrap_path,
        "--die-with-parent",
        "--unshare-all",
        "--share-net",
        "--ro-bind",
        "/",
        "/",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        "/tmp",
        "--dir",
        str(agent_dir),
        "--remount-ro",
        "/tmp",
        "--bind",
        str(agent_dir),
        str(agent_dir),
        "--tmpfs",
        str(HOST_HOME),
        "--remount-ro",
        str(HOST_HOME),
        "--ro-bind",
        str(codex_package_root),
        str(agent_dir / "codex-runtime"),
    ]
    if auth_target is not None:
        command.extend(["--ro-bind", str(CODEX_AUTH_PATH), str(auth_target)])
    command.extend(
        [
            "--setenv",
            "HOME",
            str(home_dir),
            "--setenv",
            "CODEX_HOME",
            str(codex_home_dir),
            "--setenv",
            "PATH",
            "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            "--chdir",
            str(agent_dir),
            "--",
            *codex_command,
        ]
    )
    return command


def read_agent_response(response_path: Path, stdout: str) -> str:
    """Prefer Codex's last-message file, with stdout as a fallback."""

    if response_path.is_file():
        try:
            response = response_path.read_text(
                encoding="utf-8", errors="replace"
            ).strip()
            if response:
                return response
        except OSError:
            pass
    return (stdout or "").strip()


def terminate_codex_process(process: subprocess.Popen[str]) -> None:
    """Terminate Codex and any sandbox descendants without leaving pipes open."""

    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except OSError:
            if process.poll() is None:
                process.terminate()
    else:
        if process.poll() is not None:
            return
        process.terminate()

    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass

    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError:
            if process.poll() is None:
                process.kill()
    else:
        if process.poll() is None:
            process.kill()

    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        # The caller uses a bounded communicate() cleanup below as a final
        # guard against a broken descendant holding a pipe open.
        pass


def run_codex_invocation(
    command: list[str],
    prompt: str,
    response_path: Path,
    timeout_seconds: int,
    workspace_dir: Path | None = None,
    max_workspace_bytes: int | None = None,
) -> dict[str, Any]:
    """Run Codex while enforcing both a wall-clock and workspace-size limit."""

    response_path.unlink(missing_ok=True)
    started = time.monotonic()
    process: subprocess.Popen[str] | None = None
    stop_monitor = threading.Event()
    storage_exceeded = threading.Event()
    monitor_thread: threading.Thread | None = None
    try:
        wait_for_codex_start_slot()
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=(os.name == "posix"),
        )
        if workspace_dir is not None and max_workspace_bytes is not None:

            def monitor_workspace() -> None:
                while not stop_monitor.wait(0.5):
                    if directory_size_bytes(workspace_dir) > max_workspace_bytes:
                        storage_exceeded.set()
                        try:
                            terminate_codex_process(process)
                        except (OSError, AttributeError):
                            pass
                        return

            monitor_thread = threading.Thread(
                target=monitor_workspace,
                name="openmpra-storage-monitor",
                daemon=True,
            )
            monitor_thread.start()

        try:
            stdout, stderr = process.communicate(prompt, timeout=timeout_seconds)
            timed_out = False
        except subprocess.TimeoutExpired as exc:
            partial_stdout = process_text(exc.stdout)
            partial_stderr = process_text(exc.stderr)
            terminate_codex_process(process)
            try:
                remaining_stdout, remaining_stderr = process.communicate(
                    timeout=10
                )
            except subprocess.TimeoutExpired as cleanup_exc:
                # A descendant outside the expected process group should not
                # make a timed-out worker hang forever while draining pipes.
                remaining_stdout = process_text(cleanup_exc.stdout)
                remaining_stderr = process_text(cleanup_exc.stderr)
                for stream in (process.stdout, process.stderr):
                    if stream is not None:
                        stream.close()
            stdout = partial_stdout + process_text(remaining_stdout)
            stderr = partial_stderr + process_text(remaining_stderr)
            timed_out = True

        returncode = process.returncode
        response = read_agent_response(response_path, stdout)
        if storage_exceeded.is_set():
            stderr = (stderr or "") + (
                f"\nAgent workspace exceeded {format_bytes(max_workspace_bytes or 0)}"
            )
        # Only the CLI's stderr is eligible for pause detection, and the
        # helper filters HTTP errors emitted by curl/wget inside the agent.
        # Searching stdout or the model's answer made ordinary scientific
        # answers containing words such as "rate limit" look like an outage.
        pause_reason = codex_pause_reason(stderr)
        resume_at_utc = usage_resume_at_utc(stderr)
        return {
            "response": response,
            "stdout": stdout,
            "stderr": stderr,
            "returncode": returncode,
            "timed_out": timed_out,
            "storage_exceeded": storage_exceeded.is_set(),
            "usage_limited": pause_reason == "account_usage",
            "rate_limited": pause_reason == "rate_limit",
            "pause_reason": pause_reason,
            "usage_resume_at_utc": resume_at_utc,
            "duration_seconds": round(time.monotonic() - started, 2),
        }
    finally:
        stop_monitor.set()
        if monitor_thread is not None:
            monitor_thread.join(timeout=2)


def run_codex_access_probe(timeout_seconds: int = 120) -> dict[str, Any]:
    """Run a cheap authenticated probe without web search or a study prompt."""

    agent_dir = create_agent_workspace()
    response_path = agent_dir / "probe-response.txt"
    try:
        command = build_agent_command(
            agent_dir,
            response_path,
            reasoning_effort="low",
            web_search="disabled",
        )
        return run_codex_invocation(
            command,
            "Reply with exactly CODEX_ACCESS_OK.",
            response_path,
            timeout_seconds,
        )
    finally:
        remove_agent_workspace(agent_dir)


def agent_record(
    work: dict[str, Any],
    *,
    assay_classification: str | None,
    classification_response: str,
    collection_response: str,
    status: str,
    error: str,
    returncode: int | None,
    started: float,
    classification_status: str,
    collection_status: str,
    classification_duration_seconds: float,
    collection_duration_seconds: float,
    attempt_number: int,
    package_status: str,
    db_path: Path | None = None,
    package_repair_attempts: int = 0,
    usage_limited: bool = False,
    rate_limited: bool = False,
    pause_reason: str | None = None,
    usage_resume_at_utc: str | None = None,
) -> dict[str, Any]:
    """Build one candidate attempt with classification separate from packaging."""

    response = collection_response or classification_response
    record: dict[str, Any] = {
        "record_type": ATTEMPT_RECORD_TYPE,
        "attempt_number": attempt_number,
        "openalex_id": work["openalex_id"],
        "openmpra_id": openmpra_id_for_work(work),
        "title": work.get("title", ""),
        "authors": work.get("authors", []),
        "doi": work.get("doi", ""),
        "publication_year": work.get("publication_year"),
        "publication_date": work.get("publication_date", ""),
        "matched_by": work.get("matched_by", []),
        "merged_openalex_ids": work.get("merged_openalex_ids", []),
        "assay_classification": assay_classification,
        "classification_status": classification_status,
        "collection_status": collection_status,
        "package_status": package_status,
        "status": status,
        "classification_response": classification_response,
        "collection_response": collection_response,
        "agent_response": response,
        "error": error,
        "returncode": returncode,
        "duration_seconds": round(time.monotonic() - started, 2),
        "classification_duration_seconds": classification_duration_seconds,
        "collection_duration_seconds": collection_duration_seconds,
        "model": CODEX_MODEL,
        "reasoning_effort": CODEX_REASONING_EFFORT,
        "package_repair_attempts": package_repair_attempts,
        "usage_limited": usage_limited,
        "rate_limited": rate_limited,
        "completed_at_utc": utc_now(),
    }
    if pause_reason:
        record["pause_reason"] = pause_reason
    if usage_resume_at_utc:
        record["usage_resume_at_utc"] = usage_resume_at_utc
    if db_path is not None:
        try:
            record["db_path"] = str(db_path.relative_to(PROJECT_ROOT))
        except ValueError:
            record["db_path"] = str(db_path)
    return record


def classification_mode_prompt() -> str:
    return (
        "\n\n--- ORCHESTRATOR CLASSIFICATION MODE ---\n"
        "Perform Phase 1 only. Determine the assay classification from the "
        "paper and reliable sources. Do not create the study package, do not "
        "download package data, and do not spend time collecting raw files. "
        "A paper can be classified MPRA even when its MPRA result data are "
        "not publicly accessible. Use Uncertain only when access or conflicting "
        "evidence prevents determining whether the paper performed a qualifying "
        "MPRA. The first non-empty response line must be exactly the label.\n"
        "--- END ORCHESTRATOR CLASSIFICATION MODE ---\n"
    )


def collection_mode_prompt(
    max_package_bytes: int,
    max_single_file_bytes: int,
    max_package_files: int,
    max_agent_workspace_bytes: int,
) -> str:
    return (
        "\n\n--- ORCHESTRATOR COLLECTION MODE ---\n"
        "Phase 1 has classified this paper as MPRA. Do not change that assay "
        "classification based solely on data availability. Now attempt Phase 2 "
        "package collection at the exact supplied path. If legally accessible "
        "machine-readable MPRA result data cannot be found, remove any incomplete "
        "package and respond with MPRA plus a concise explanation that the package "
        "is incomplete; never invent or transcribe unavailable data.\n\n"
        "Prefer processed, source-native barcode/count/result tables when they "
        "contain the MPRA measurements. Do not download redundant FASTQ, BAM, "
        "SRA, or other raw sequencing archives when equivalent processed MPRA "
        "results are available. Link or mention skipped raw-read sources in "
        "metadata comments instead. The final package limits are: "
        f"{format_bytes(max_package_bytes)} total, "
        f"{format_bytes(max_single_file_bytes)} per file, and "
        f"{max_package_files} files. The complete temporary workspace, including "
        f"downloads made while researching, is limited to "
        f"{format_bytes(max_agent_workspace_bytes)}; delete temporary archives "
        "as soon as they are no longer needed.\n\n"
        "If a package is created, recheck it against the complete embedded "
        "FORMAT.md before responding. The first non-empty response line must "
        "be exactly MPRA.\n"
        "--- END ORCHESTRATOR COLLECTION MODE ---\n"
    )


def run_agent(
    work: dict[str, Any],
    prompt_template: str,
    definition_text: str,
    format_text: str,
    classification_timeout_seconds: int,
    collection_timeout_seconds: int,
    attempt_number: int,
    max_package_bytes: int,
    max_single_file_bytes: int,
    max_package_files: int,
    max_agent_workspace_bytes: int,
) -> dict[str, Any]:
    """Classify one work, then optionally collect its package."""

    started = time.monotonic()
    agent_dir = create_agent_workspace()
    response_path = agent_dir / "response.txt"
    classification_response = ""
    collection_response = ""
    classification_duration = 0.0
    collection_duration = 0.0
    classification_status = "not_run"
    collection_status = "not_run"
    assay_classification: str | None = None
    package_status = "not_applicable"
    package_repair_attempts = 0
    db_path: Path | None = None
    returncode: int | None = None
    try:
        prompt = render_agent_prompt(
            prompt_template,
            definition_text,
            format_text,
            work,
            agent_dir,
        )
        command = build_agent_command(agent_dir, response_path)

        classification_result = run_codex_invocation(
            command,
            prompt + classification_mode_prompt(),
            response_path,
            classification_timeout_seconds,
            workspace_dir=agent_dir,
            max_workspace_bytes=max_agent_workspace_bytes,
        )
        classification_response = classification_result["response"]
        classification_duration = classification_result["duration_seconds"]
        returncode = classification_result["returncode"]
        if classification_result.get("pause_reason"):
            classification_status = "usage_limited"
            resume_at_utc = classification_result.get("usage_resume_at_utc")
            pause_reason = classification_result["pause_reason"]
            if pause_reason == "account_usage":
                error = (
                    "Codex account usage limit reached; this work was paused "
                    "before classification."
                )
            else:
                classification_status = "rate_limited"
                error = (
                    "Codex request rate limit reached; this work was paused "
                    "before classification."
                )
            if resume_at_utc:
                error += f" Retry after {resume_at_utc}."
            return agent_record(
                work,
                assay_classification=None,
                classification_response="",
                collection_response="",
                status="paused",
                error=error,
                returncode=returncode,
                started=started,
                classification_status=classification_status,
                collection_status=collection_status,
                classification_duration_seconds=classification_duration,
                collection_duration_seconds=collection_duration,
                attempt_number=attempt_number,
                package_status=(
                    "usage_limited"
                    if pause_reason == "account_usage"
                    else "rate_limited"
                ),
                usage_limited=pause_reason == "account_usage",
                rate_limited=pause_reason == "rate_limit",
                pause_reason=pause_reason,
                usage_resume_at_utc=resume_at_utc,
            )
        if classification_result.get("storage_exceeded"):
            classification_status = "storage_exceeded"
            return agent_record(
                work,
                assay_classification=None,
                classification_response=classification_response,
                collection_response="",
                status="failed",
                error=(
                    "Codex classification exceeded the temporary workspace limit: "
                    + subprocess_diagnostic(
                        classification_result["stderr"],
                        classification_result["stdout"],
                        classification_response,
                        returncode,
                    )
                ),
                returncode=returncode,
                started=started,
                classification_status=classification_status,
                collection_status=collection_status,
                classification_duration_seconds=classification_duration,
                collection_duration_seconds=collection_duration,
                attempt_number=attempt_number,
                package_status="workspace_limit",
            )
        if classification_result["timed_out"]:
            classification_status = "timeout"
            return agent_record(
                work,
                assay_classification=None,
                classification_response=classification_response,
                collection_response="",
                status="timeout",
                error=(
                    "Codex classification timed out: "
                    + subprocess_diagnostic(
                        classification_result["stderr"],
                        classification_result["stdout"],
                        classification_response,
                    )
                ),
                returncode=None,
                started=started,
                classification_status=classification_status,
                collection_status=collection_status,
                classification_duration_seconds=classification_duration,
                collection_duration_seconds=collection_duration,
                attempt_number=attempt_number,
                package_status=package_status,
            )

        assay_classification = extract_label(classification_response)
        if classification_result["returncode"] != 0 or not assay_classification:
            classification_status = "failed"
            error = subprocess_diagnostic(
                classification_result["stderr"],
                classification_result["stdout"],
                classification_response,
                classification_result["returncode"],
            )
            return agent_record(
                work,
                assay_classification=assay_classification,
                classification_response=(
                    classification_response if assay_classification else ""
                ),
                collection_response="",
                status="failed",
                error=error,
                returncode=classification_result["returncode"],
                started=started,
                classification_status=classification_status,
                collection_status=collection_status,
                classification_duration_seconds=classification_duration,
                collection_duration_seconds=collection_duration,
                attempt_number=attempt_number,
                package_status=package_status,
            )
        classification_status = "completed"

        openmpra_id = openmpra_id_for_work(work)
        package_dir = agent_dir / openmpra_id
        if assay_classification != "MPRA":
            if package_dir.exists() or package_dir.is_symlink():
                discard_path(package_dir)
                package_status = "unexpected"
                return agent_record(
                    work,
                    assay_classification=assay_classification,
                    classification_response=classification_response,
                    collection_response="",
                    status="failed",
                    error=(
                        f"classification agent created {package_dir} for "
                        f"{assay_classification}; it was discarded"
                    ),
                    returncode=classification_result["returncode"],
                    started=started,
                    classification_status=classification_status,
                    collection_status=collection_status,
                    classification_duration_seconds=classification_duration,
                    collection_duration_seconds=collection_duration,
                    attempt_number=attempt_number,
                    package_status=package_status,
                )
            return agent_record(
                work,
                assay_classification=assay_classification,
                classification_response=classification_response,
                collection_response="",
                status="completed",
                error="",
                returncode=classification_result["returncode"],
                started=started,
                classification_status=classification_status,
                collection_status=collection_status,
                classification_duration_seconds=classification_duration,
                collection_duration_seconds=collection_duration,
                attempt_number=attempt_number,
                package_status=package_status,
            )

        collection_started = time.monotonic()
        collection_deadline = collection_started + collection_timeout_seconds
        collection_prompt = prompt + collection_mode_prompt(
            max_package_bytes,
            max_single_file_bytes,
            max_package_files,
            max_agent_workspace_bytes,
        )
        validation_errors: list[str] = []
        for attempt in range(MAX_PACKAGE_REPAIR_ATTEMPTS + 1):
            remaining = int(collection_deadline - time.monotonic())
            if remaining <= 0:
                collection_status = "timeout"
                package_status = "collection_timeout"
                collection_duration = round(time.monotonic() - collection_started, 2)
                return agent_record(
                    work,
                    assay_classification=assay_classification,
                    classification_response=classification_response,
                    collection_response=collection_response,
                    status="timeout",
                    error="Codex package-collection phase timed out",
                    returncode=None,
                    started=started,
                    classification_status=classification_status,
                    collection_status=collection_status,
                    classification_duration_seconds=classification_duration,
                    collection_duration_seconds=collection_duration,
                    attempt_number=attempt_number,
                    package_status=package_status,
                    package_repair_attempts=package_repair_attempts,
                )

            attempt_prompt = collection_prompt
            if validation_errors:
                feedback_lines = "\n".join(f"- {error}" for error in validation_errors)
                attempt_prompt += (
                    "\n\n--- ORCHESTRATOR VALIDATION FEEDBACK ---\n"
                    "Your previous package was not accepted because it failed "
                    "these checks:\n"
                    f"{feedback_lines}\n\n"
                    "Fix the package at the exact supplied path. Preserve all "
                    "source-native data, omit redundant raw sequencing, and do "
                    "not invent missing material. Use the same OpenMPRA ID. "
                    "Recheck the complete package before responding.\n"
                    "--- END ORCHESTRATOR VALIDATION FEEDBACK ---\n"
                )

            collection_result = run_codex_invocation(
                command,
                attempt_prompt,
                response_path,
                max(1, remaining),
                workspace_dir=agent_dir,
                max_workspace_bytes=max_agent_workspace_bytes,
            )
            collection_response = collection_result["response"]
            collection_duration = round(time.monotonic() - collection_started, 2)
            returncode = collection_result["returncode"]
            if collection_result.get("pause_reason"):
                collection_status = collection_result["pause_reason"]
                resume_at_utc = collection_result.get("usage_resume_at_utc")
                pause_reason = collection_result["pause_reason"]
                if pause_reason == "account_usage":
                    error = (
                        "Codex account usage limit reached; this work was paused "
                        "during package collection."
                    )
                else:
                    error = (
                        "Codex request rate limit reached; this work was paused "
                        "during package collection."
                    )
                if resume_at_utc:
                    error += f" Retry after {resume_at_utc}."
                return agent_record(
                    work,
                    assay_classification=assay_classification,
                    classification_response=classification_response,
                    collection_response="",
                    status="paused",
                    error=error,
                    returncode=returncode,
                    started=started,
                    classification_status=classification_status,
                    collection_status=collection_status,
                    classification_duration_seconds=classification_duration,
                    collection_duration_seconds=collection_duration,
                    attempt_number=attempt_number,
                    package_status=(
                        "usage_limited"
                        if pause_reason == "account_usage"
                        else "rate_limited"
                    ),
                    package_repair_attempts=package_repair_attempts,
                    usage_limited=pause_reason == "account_usage",
                    rate_limited=pause_reason == "rate_limit",
                    pause_reason=pause_reason,
                    usage_resume_at_utc=resume_at_utc,
                )
            if collection_result.get("storage_exceeded"):
                collection_status = "storage_exceeded"
                package_status = "workspace_limit"
                return agent_record(
                    work,
                    assay_classification=assay_classification,
                    classification_response=classification_response,
                    collection_response=collection_response,
                    status="failed",
                    error=(
                        "Codex package collection exceeded the temporary workspace limit: "
                        + subprocess_diagnostic(
                            collection_result["stderr"],
                            collection_result["stdout"],
                            collection_response,
                            returncode,
                        )
                    ),
                    returncode=returncode,
                    started=started,
                    classification_status=classification_status,
                    collection_status=collection_status,
                    classification_duration_seconds=classification_duration,
                    collection_duration_seconds=collection_duration,
                    attempt_number=attempt_number,
                    package_status=package_status,
                    package_repair_attempts=package_repair_attempts,
                )
            if collection_result["timed_out"]:
                collection_status = "timeout"
                package_status = "collection_timeout"
                return agent_record(
                    work,
                    assay_classification=assay_classification,
                    classification_response=classification_response,
                    collection_response=collection_response,
                    status="timeout",
                    error=(
                        "Codex package-collection timed out: "
                        + subprocess_diagnostic(
                            collection_result["stderr"],
                            collection_result["stdout"],
                            collection_response,
                        )
                    ),
                    returncode=None,
                    started=started,
                    classification_status=classification_status,
                    collection_status=collection_status,
                    classification_duration_seconds=classification_duration,
                    collection_duration_seconds=collection_duration,
                    attempt_number=attempt_number,
                    package_status=package_status,
                    package_repair_attempts=package_repair_attempts,
                )

            collection_label = extract_label(collection_response)
            if collection_result["returncode"] != 0 or collection_label not in {
                "MPRA",
                "Uncertain",
            }:
                collection_status = "failed"
                package_status = "collection_failed"
                error = subprocess_diagnostic(
                    collection_result["stderr"],
                    collection_result["stdout"],
                    collection_response,
                    collection_result["returncode"],
                )
                if collection_label and collection_label != "MPRA":
                    error = (
                        "Package-collection phase contradicted the prior MPRA "
                        f"classification with {collection_label!r}: {error}"
                    )
                return agent_record(
                    work,
                    assay_classification=assay_classification,
                    classification_response=classification_response,
                    collection_response=(
                        collection_response if collection_label else ""
                    ),
                    status="failed",
                    error=error,
                    returncode=collection_result["returncode"],
                    started=started,
                    classification_status=classification_status,
                    collection_status=collection_status,
                    classification_duration_seconds=classification_duration,
                    collection_duration_seconds=collection_duration,
                    attempt_number=attempt_number,
                    package_status=package_status,
                    package_repair_attempts=package_repair_attempts,
                )

            if collection_label == "Uncertain" and (
                package_dir.exists() or package_dir.is_symlink()
            ):
                collection_status = "failed"
                package_status = "collection_uncertain"
                return agent_record(
                    work,
                    assay_classification=assay_classification,
                    classification_response=classification_response,
                    collection_response=collection_response,
                    status="failed",
                    error=(
                        "Package-collection phase returned Uncertain after creating "
                        "a package; the package was not accepted"
                    ),
                    returncode=collection_result["returncode"],
                    started=started,
                    classification_status=classification_status,
                    collection_status=collection_status,
                    classification_duration_seconds=classification_duration,
                    collection_duration_seconds=collection_duration,
                    attempt_number=attempt_number,
                    package_status=package_status,
                    package_repair_attempts=package_repair_attempts,
                )

            if not package_dir.exists() and not package_dir.is_symlink():
                collection_status = "completed_no_package"
                package_status = "incomplete"
                return agent_record(
                    work,
                    assay_classification=assay_classification,
                    classification_response=classification_response,
                    collection_response=collection_response,
                    status="completed",
                    error="",
                    returncode=collection_result["returncode"],
                    started=started,
                    classification_status=classification_status,
                    collection_status=collection_status,
                    classification_duration_seconds=classification_duration,
                    collection_duration_seconds=collection_duration,
                    attempt_number=attempt_number,
                    package_status=package_status,
                    package_repair_attempts=package_repair_attempts,
                )

            package_errors = validate_study_package(
                package_dir,
                openmpra_id,
                normalize_work_id(work.get("openalex_id")),
                max_package_bytes=max_package_bytes,
                max_single_file_bytes=max_single_file_bytes,
                max_package_files=max_package_files,
            )
            if package_errors:
                validation_errors = package_errors
                if attempt < MAX_PACKAGE_REPAIR_ATTEMPTS:
                    package_repair_attempts += 1
                    continue
                collection_status = "validation_failed"
                package_status = "invalid"
                return agent_record(
                    work,
                    assay_classification=assay_classification,
                    classification_response=classification_response,
                    collection_response=collection_response,
                    status="failed",
                    error=(
                        "MPRA package validation failed after "
                        f"{package_repair_attempts} repair attempt(s): "
                        + " | ".join(package_errors)
                    ),
                    returncode=collection_result["returncode"],
                    started=started,
                    classification_status=classification_status,
                    collection_status=collection_status,
                    classification_duration_seconds=classification_duration,
                    collection_duration_seconds=collection_duration,
                    attempt_number=attempt_number,
                    package_status=package_status,
                    package_repair_attempts=package_repair_attempts,
                )

            destination, handoff_errors = handoff_study_package(
                agent_dir,
                work,
                max_package_bytes=max_package_bytes,
                max_single_file_bytes=max_single_file_bytes,
                max_package_files=max_package_files,
            )
            if handoff_errors:
                validation_errors = handoff_errors
                if attempt < MAX_PACKAGE_REPAIR_ATTEMPTS:
                    package_repair_attempts += 1
                    continue
                collection_status = "handoff_failed"
                package_status = "handoff_failed"
                return agent_record(
                    work,
                    assay_classification=assay_classification,
                    classification_response=classification_response,
                    collection_response=collection_response,
                    status="failed",
                    error=(
                        "Validated package could not be handed off: "
                        + " | ".join(handoff_errors)
                    ),
                    returncode=collection_result["returncode"],
                    started=started,
                    classification_status=classification_status,
                    collection_status=collection_status,
                    classification_duration_seconds=classification_duration,
                    collection_duration_seconds=collection_duration,
                    attempt_number=attempt_number,
                    package_status=package_status,
                    package_repair_attempts=package_repair_attempts,
                )

            collection_status = "moved"
            package_status = "moved"
            db_path = destination
            return agent_record(
                work,
                assay_classification=assay_classification,
                classification_response=classification_response,
                collection_response=collection_response,
                status="completed",
                error="",
                returncode=collection_result["returncode"],
                started=started,
                classification_status=classification_status,
                collection_status=collection_status,
                classification_duration_seconds=classification_duration,
                collection_duration_seconds=collection_duration,
                attempt_number=attempt_number,
                package_status=package_status,
                db_path=db_path,
                package_repair_attempts=package_repair_attempts,
            )

        raise RuntimeError("package repair loop exited unexpectedly")
    except Exception as exc:  # Keep one agent failure from losing the whole run.
        return agent_record(
            work,
            assay_classification=assay_classification,
            classification_response=classification_response,
            collection_response=collection_response,
            status="failed",
            error=f"{type(exc).__name__}: {exc}",
            returncode=returncode,
            started=started,
            classification_status=classification_status,
            collection_status=collection_status,
            classification_duration_seconds=classification_duration,
            collection_duration_seconds=collection_duration,
            attempt_number=attempt_number,
            package_status=package_status,
            db_path=db_path,
            package_repair_attempts=package_repair_attempts,
        )
    finally:
        remove_agent_workspace(agent_dir)

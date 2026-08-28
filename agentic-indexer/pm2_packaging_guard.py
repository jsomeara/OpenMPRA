#!/usr/bin/env python3
"""Run the packaging queue with crash-only PM2 resurrection semantics.

PM2 is configured with ``autorestart: false``. If the queue process exits on
its own, this guard removes its app from PM2's saved process list, so it will
not be restarted immediately or after a later reboot. If the host loses power
or the guard is killed abruptly, that cleanup cannot run and the saved PM2
entry remains available for the startup hook to resurrect after reboot.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time


REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
RUNNER = REPOSITORY_ROOT / "agentic-indexer" / "run_mpra_packaging.py"
DEFAULT_APP_NAME = "openmpra-packaging"


def executable(name: str) -> str:
    """Find an installed executable without assuming a particular installer."""

    found = shutil.which(name)
    if found:
        return found
    nvm_candidates = sorted(
        (Path.home() / ".nvm" / "versions" / "node").glob(f"*/bin/{name}"),
        reverse=True,
    )
    candidates = (
        *nvm_candidates,
        Path.home() / ".local" / "bin" / name,
        Path.home() / ".npm-global" / "bin" / name,
        Path("/usr/local/bin") / name,
        Path("/usr/bin") / name,
    )
    for candidate in candidates:
        if candidate.is_file() and candidate.stat().st_mode & 0o111:
            return str(candidate)
    return name


def remove_saved_pm2_app(app_name: str) -> None:
    """Remove this app from PM2 and persist the remaining process list."""

    # Give PM2 time to observe the parent exiting before mutating its process
    # list. A detached helper is used because PM2 may terminate this process
    # as soon as its managed script exits.
    time.sleep(2.0)
    pm2 = executable("pm2")
    quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    subprocess.run([pm2, "delete", app_name], check=False, **quiet)
    subprocess.run([pm2, "save"], check=False, **quiet)


def schedule_saved_app_cleanup(app_name: str) -> None:
    """Detach a cleanup helper so PM2 cannot restart an ordinary exit."""

    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--cleanup-saved-app",
        app_name,
    ]
    subprocess.Popen(
        command,
        cwd=REPOSITORY_ROOT,
        env=os.environ.copy(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )


def run_queue() -> int:
    uv = executable("uv")
    command = [uv, "run", "python", str(RUNNER)]
    if os.environ.get("OPENMPRA_RETRY_FAILED", "1").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }:
        command.append("--retry-failed")

    child = subprocess.Popen(command, cwd=REPOSITORY_ROOT, env=os.environ.copy())
    interrupted_by_parent = False

    def forward_signal(signum: int, _frame: object) -> None:
        nonlocal interrupted_by_parent
        interrupted_by_parent = True
        if child.poll() is None:
            try:
                child.send_signal(signum)
            except ProcessLookupError:
                pass

    signal.signal(signal.SIGINT, forward_signal)
    signal.signal(signal.SIGTERM, forward_signal)
    returncode = child.wait()

    # A non-negative return code means the child exited by itself, including
    # its own error exit. In both cases the task is finished for this run and
    # must not be resurrected. Signals from PM2/systemd are intentionally
    # treated differently: preserve the saved app for the next boot.
    if not interrupted_by_parent and returncode >= 0:
        schedule_saved_app_cleanup(
            os.environ.get("OPENMPRA_PM2_APP", DEFAULT_APP_NAME)
        )

    if returncode < 0:
        return 128 + (-returncode)
    return returncode


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--cleanup-saved-app":
        remove_saved_pm2_app(sys.argv[2])
        return 0
    if len(sys.argv) != 1:
        print(f"usage: {Path(sys.argv[0]).name}", file=sys.stderr)
        return 2
    return run_queue()


if __name__ == "__main__":
    raise SystemExit(main())

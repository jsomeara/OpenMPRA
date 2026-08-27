#!/bin/sh

# Keep the resumable OpenMPRA indexer running until it exits successfully.
# Account exhaustion and transient request rate limiting are distinct pause
# states; recovery probes never re-run the whole queue while access is down.

set -u

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PROJECT_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)
PAUSE_PATH="$SCRIPT_DIR/usage_pause.json"
DONE_MARKER="$SCRIPT_DIR/.graceful-exit"
STOP_MARKER="$SCRIPT_DIR/.stop-requested"
WORKERS="${OPENMPRA_WORKERS:-10}"
PYTHON_BIN="${OPENMPRA_PYTHON_BIN:-python3}"

PATH="${HOME:-/home/$(id -un)}/.local/bin:${HOME:-/home/$(id -un)}/.local/opt/usr/bin:/usr/local/bin:/usr/bin:/bin"
export PATH

if [ -n "${OPENMPRA_UV_BIN:-}" ]; then
    UV_BIN="$OPENMPRA_UV_BIN"
elif [ -x "${HOME:-/home/$(id -un)}/.local/bin/uv" ]; then
    UV_BIN="${HOME:-/home/$(id -un)}/.local/bin/uv"
else
    UV_BIN=$(command -v uv 2>/dev/null || true)
fi

if [ -z "$UV_BIN" ] || [ ! -x "$UV_BIN" ]; then
    printf '[%s] uv is unavailable; supervisor cannot run the indexer\n' \
        "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    exit 125
fi

pause_wait_seconds() {
    if [ ! -f "$PAUSE_PATH" ]; then
        printf '900\n'
        return
    fi

    "$PYTHON_BIN" - "$PAUSE_PATH" 2>/dev/null <<'PY' || printf '900\n'
import json
import sys
from datetime import datetime, timezone

try:
    with open(sys.argv[1], encoding="utf-8") as handle:
        state = json.load(handle)
    reason = state.get("pause_reason")
    default_wait = 120 if reason in {"rate_limit", "probe_failed"} else 900
    value = state.get("resume_at_utc")
    if not value:
        print(default_wait)
        raise SystemExit
    resume = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if resume.tzinfo is None:
        raise ValueError("retry time has no timezone")
    remaining = int((resume.astimezone(timezone.utc) - datetime.now(timezone.utc)).total_seconds())
    if remaining <= 0:
        raise ValueError("retry time has passed")
    print(min(7 * 24 * 60 * 60, remaining + 60))
except Exception:
    print(default_wait if "default_wait" in locals() else 900)
PY
}

wait_for_usage() {
    seconds=$(pause_wait_seconds)
    case "$seconds" in
        *[!0-9]*|'') seconds=900 ;;
    esac
    printf '[%s] Codex access is paused; next probe in %s seconds\n' \
        "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$seconds"
    while [ "$seconds" -gt 0 ]; do
        if [ -f "$STOP_MARKER" ]; then
            exit 0
        fi
        chunk=$seconds
        if [ "$chunk" -gt 300 ]; then
            chunk=300
        fi
        sleep "$chunk"
        seconds=$((seconds - chunk))
    done
}

attempt=0
delay=30
while :; do
    if [ -f "$DONE_MARKER" ] || [ -f "$STOP_MARKER" ]; then
        exit 0
    fi

    probe=0
    if [ -f "$PAUSE_PATH" ]; then
        wait_for_usage
        if [ -f "$STOP_MARKER" ]; then
            exit 0
        fi
        probe=1
    fi

    attempt=$((attempt + 1))
    printf '[%s] starting indexer attempt %s with %s workers\n' \
        "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$attempt" "$WORKERS"

    if ! cd "$PROJECT_ROOT"; then
        printf '[%s] cannot enter project directory; retrying in %s seconds\n' \
            "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$delay"
        sleep "$delay"
        continue
    fi

    set --
    if [ "$probe" -eq 1 ]; then
        printf '[%s] probing Codex access before resuming the queue\n' \
            "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
        set -- --usage-probe
    fi

    "$UV_BIN" run --project "$PROJECT_ROOT" python "$SCRIPT_DIR/find_mpra.py" \
        --format text --workers "$WORKERS" "$@"
    exit_code=$?

    if [ "$exit_code" -eq 0 ]; then
        rm -f "$PAUSE_PATH"
        touch "$DONE_MARKER"
        printf '[%s] indexer exited gracefully; supervisor is stopping\n' \
            "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
        exit 0
    fi

    if [ "$exit_code" -eq 75 ]; then
        # find_mpra.py has persisted the pause state.  The top of the loop
        # performs exactly one bounded wait before the next recovery probe.
        delay=30
        continue
    fi

    if [ "$exit_code" -eq 76 ]; then
        rm -f "$PAUSE_PATH"
        printf '[%s] Codex access recovered; resuming the full queue\n' \
            "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
        delay=30
        continue
    fi

    printf '[%s] indexer exited with code %s; retrying in %s seconds\n' \
        "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$exit_code" "$delay"
    sleep "$delay"
    if [ "$delay" -lt 300 ]; then
        delay=$((delay + 30))
    fi
done

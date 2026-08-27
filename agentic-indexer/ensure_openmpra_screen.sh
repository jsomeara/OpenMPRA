#!/bin/sh

# Start one detached GNU screen session.  Run this from cron at reboot and
# periodically so an accidentally lost screen process is repaired.

set -u

USER_HOME="${HOME:-/home/$(id -un)}"
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SUPERVISOR="$SCRIPT_DIR/run_openmpra_supervised.sh"
SCREEN_NAME="${OPENMPRA_SCREEN_NAME:-openmpra-indexer}"
SCREEN_LOG="$SCRIPT_DIR/screen.log"
LOCK_FILE="$SCRIPT_DIR/.supervisor.lock"
DONE_MARKER="$SCRIPT_DIR/.graceful-exit"
STOP_MARKER="$SCRIPT_DIR/.stop-requested"
SCREEN_DIR="${SCREENDIR:-$USER_HOME/.screen}"

PATH="$USER_HOME/.local/bin:$USER_HOME/.local/opt/usr/bin:/usr/local/bin:/usr/bin:/bin"
export PATH
export SCREENDIR="$SCREEN_DIR"

if [ -x "$USER_HOME/.local/opt/usr/bin/screen" ]; then
    SCREEN_BIN="$USER_HOME/.local/opt/usr/bin/screen"
elif [ -x "$USER_HOME/.local/bin/screen" ]; then
    SCREEN_BIN="$USER_HOME/.local/bin/screen"
else
    SCREEN_BIN=$(command -v screen 2>/dev/null || true)
fi

if [ -z "$SCREEN_BIN" ] || [ ! -x "$SCREEN_BIN" ]; then
    printf 'GNU screen is unavailable\n' >&2
    exit 125
fi

mkdir -p "$SCREEN_DIR"
chmod 700 "$SCREEN_DIR"

if [ -f "$DONE_MARKER" ] || [ -f "$STOP_MARKER" ]; then
    exit 0
fi

if "$SCREEN_BIN" -list 2>/dev/null | grep -Eq "[.]${SCREEN_NAME}[[:space:]]"; then
    exit 0
fi

exec "$SCREEN_BIN" -dmS "$SCREEN_NAME" -L -Logfile "$SCREEN_LOG" \
    /usr/bin/flock -n "$LOCK_FILE" "$SUPERVISOR"

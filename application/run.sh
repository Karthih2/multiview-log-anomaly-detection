#!/usr/bin/env bash
# LogSight - install what is missing and start the app (Linux / macOS).
# Needs Python 3.10 and, only to rebuild the dashboard, Node.js 22.
set -euo pipefail
cd "$(dirname "$0")"

VENV_PY=".venv/bin/python"

if [ -x "$VENV_PY" ] && ! "$VENV_PY" -c "import sys" >/dev/null 2>&1; then
    echo "[logsight] The existing .venv is broken; recreating it..."
    rm -rf .venv
fi

if [ ! -x "$VENV_PY" ]; then
    PY=""
    for candidate in python3.10 python3 python; do
        if command -v "$candidate" >/dev/null 2>&1; then PY="$candidate"; break; fi
    done
    if [ -z "$PY" ]; then
        echo "[logsight] Python 3.10 was not found. Install it and run this script again." >&2
        exit 1
    fi
    echo "[logsight] Creating the Python environment in .venv with $PY ..."
    "$PY" -m venv .venv
fi

exec "$VENV_PY" launch.py "$@"

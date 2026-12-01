#!/usr/bin/env bash
# LogSight research track (Linux / macOS).
#   ./research.sh setup       create .venv and install requirements.txt
#   ./research.sh pipeline    run the full experiment (extra args go to run_pipeline.py)
#   ./research.sh notebooks   open JupyterLab in notebooks/
set -euo pipefail
cd "$(dirname "$0")"
VENV_PY=".venv/bin/python"
cmd="${1:-help}"; shift || true

if [ "$cmd" = "help" ]; then
    sed -n '2,5p' "$0" | sed 's/^# //'; exit 0
fi

if [ ! -x "$VENV_PY" ]; then
    PY=""; for c in python3.10 python3 python; do command -v "$c" >/dev/null 2>&1 && { PY="$c"; break; }; done
    [ -n "$PY" ] || { echo "[research] Python 3.10 not found." >&2; exit 1; }
    echo "[research] Creating the Python environment in .venv with $PY ..."
    "$PY" -m venv .venv
    "$VENV_PY" -m pip install --upgrade pip
    "$VENV_PY" -m pip install -r requirements.txt
fi

case "$cmd" in
    setup)     exec "$VENV_PY" -m pip install -r requirements.txt ;;
    pipeline)  exec "$VENV_PY" run_pipeline.py "$@" ;;
    notebooks) exec "$VENV_PY" -m jupyter lab --notebook-dir=notebooks ;;
    *) echo "[research] Unknown command '$cmd'. Run ./research.sh help." >&2; exit 1 ;;
esac

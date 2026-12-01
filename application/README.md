# LogSight — Application

The runnable product: upload a BGL log, the three-view pipeline runs in the
background, and the dashboard shows flagged lines, incidents and likely root
causes. Everything the app needs is in this folder, and every command runs
from here. It never reads labels and uses no files outside this folder.

## Start it

| Platform | How |
|---|---|
| Windows | Double-click **`run.bat`** |
| Linux / macOS | `./run.sh` |

The browser opens at **http://127.0.0.1:8000** (API docs at `/docs`). Upload a
demo log from `samples/` on the Upload page.

What the launcher (`launch.py`) does each time:

1. Creates `.venv` with Python 3.10 if it does not exist.
2. Compares every pin in `requirements.txt` with what is installed and runs pip
   only when something is missing or at the wrong version.
3. Rebuilds the dashboard (`frontend/dist`) with npm when the frontend sources
   are newer than the build. Without Node.js, or offline, it serves the existing build.
4. Starts one server for the API and the dashboard (next free port if 8000 is busy).

Options: `run.bat --port 9000`, `--no-browser`, `--skip-build`, `--check`
(prepare everything and exit).

The first analysis downloads the Sentence-BERT model `all-MiniLM-L6-v2`
(~90 MB) from Hugging Face once. After that the app works offline.

**Requirements:** Python 3.10. Node.js 22 only if you change the frontend.

## Other ways to run

```bash
# Docker: dashboard at http://localhost:8080
docker compose up --build

# Development: hot-reloading dashboard at http://localhost:5173
cd backend  && ../.venv/Scripts/python -m uvicorn app.main:app --reload
cd frontend && npm install && npm run dev

# Command line, no browser (from backend/)
../.venv/Scripts/python -m app.cli run ../samples/BGL_sample1of5_2005-06-16_to_2005-06-21_50000-lines_6.2pct-anomalies.log

# Tests (from this folder)
.venv/Scripts/python -m pytest backend/tests
```

On Linux/macOS use `.venv/bin/python` instead of `.venv/Scripts/python`.

## Layout

```
application/
├── run.bat, run.sh        one-click start
├── launch.py              environment check, dashboard build, server start
├── requirements.txt       pinned Python packages (Python 3.10)
├── engine/                pipeline code: ingest, Drain3, features, detection, RCA, SHAP
├── backend/               FastAPI + SQLite; see backend/README.md
│   ├── config/pipeline.yaml   every pipeline parameter
│   ├── storage/               uploads, database and caches (created on first use)
│   └── tests/                 pytest suite
├── frontend/              React + Vite dashboard; see frontend/README.md
├── samples/               five 50,000-line BGL demo logs
├── artifacts/             research outputs for `app.cli import-artifacts`
├── docs/                  SRS, architecture diagrams, screenshots, CHANGES.md, SEMANTIC_VIEW_NOTE.md
├── design/                PRODUCT.md, DESIGN.md, design references and review captures
└── docker-compose.yml     backend + nginx frontend containers
```

`engine/` is the application's own pipeline code; change it freely here.

## Settings

- Backend runtime settings: copy `backend/.env.example` to `backend/.env`
  (all settings use the `LOGSIGHT_` prefix).
- Pipeline parameters: `backend/config/pipeline.yaml`. `null` means "use the
  default of the engine function".
- Frontend dev settings: `frontend/.env.example`.

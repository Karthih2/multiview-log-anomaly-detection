"""RETIRED (final method: logsight_run.py). Run the old BGL pipeline (research/bgl_prep/ only; the legacy engine/ is not used).

    python run_pipeline.py                  # all stages in order
    python run_pipeline.py --list
    python run_pipeline.py --from temporal  # resume
    python run_pipeline.py --only manifest

Input: data/raw/bgl/BGL.log, opened read-only; a size/mtime check fails the run if it changes.
Each stage is a fresh process (memory is freed between stages). Per-stage timings go to
results/tables/bgl_stage_runtime.csv. Labels are never read here; label tables live in
evaluation/ (python -m evaluation.bgl_label_distribution).
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
RAW = HERE / "data" / "raw" / "bgl" / "BGL.log"
RUNTIME_CSV = HERE / "results" / "tables" / "bgl_stage_runtime.csv"

STAGES = [  # (name, module, main output)
    ("ingest", "bgl_prep.pipeline", "bgl_cleaned.parquet, split_indices.json"),
    ("duplicates", "bgl_prep.duplicates", "bgl_duplicate_policy.csv"),
    ("parse", "bgl_prep.parse_run", "bgl_parsed.parquet"),
    ("structural", "bgl_prep.structural_run", "bgl_structural_*"),
    ("semantic", "bgl_prep.semantic_run", "bgl_semantic_*"),
    ("temporal", "bgl_prep.temporal_run", "bgl_temporal_*"),
    ("fusion", "bgl_prep.fusion_run", "bgl_fusion_*, bgl_threshold_outputs"),
    ("manifest", "bgl_prep.manifest", "bgl_run_manifest.csv"),
]
NAMES = [s[0] for s in STAGES]


def raw_state() -> tuple[int, int]:
    st = RAW.stat()
    return st.st_size, st.st_mtime_ns


def save_runtime(rows: list[dict]) -> None:
    RUNTIME_CSV.parent.mkdir(parents=True, exist_ok=True)
    new = pd.DataFrame(rows)
    if RUNTIME_CSV.exists():
        old = pd.read_csv(RUNTIME_CSV)
        new = pd.concat([old[~old["stage"].isin(new["stage"])], new], ignore_index=True)
    new["order"] = new["stage"].map(NAMES.index)
    new.sort_values("order").drop(columns="order").to_csv(RUNTIME_CSV, index=False)


def main() -> int:
    ap = argparse.ArgumentParser(description="Run the BGL research pipeline.")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--from", dest="start", choices=NAMES)
    ap.add_argument("--to", dest="end", choices=NAMES)
    ap.add_argument("--only", nargs="+", choices=NAMES)
    a = ap.parse_args()
    if a.list:
        for i, (n, m, o) in enumerate(STAGES, 1):
            print(f"{i}. {n:<11} python -m {m:<26} -> {o}")
        return 0
    if a.only:
        sel = [s for s in STAGES if s[0] in a.only]
    else:
        sel = STAGES[(NAMES.index(a.start) if a.start else 0):(NAMES.index(a.end) + 1 if a.end else len(STAGES))]
    if not RAW.exists():
        print(f"Missing {RAW}", file=sys.stderr)
        return 1
    before, rows = raw_state(), []
    for name, module, _ in sel:
        print(f"=== {name}: python -m {module}", flush=True)
        t0, started = time.perf_counter(), datetime.now(timezone.utc).isoformat(timespec="seconds")
        code = subprocess.call([sys.executable, "-m", module], cwd=HERE)
        rows.append({"stage": name, "module": module, "started_utc": started,
                     "seconds": round(time.perf_counter() - t0, 1), "exit_code": code})
        save_runtime(rows[-1:])
        if code:
            print(f"Stage '{name}' failed ({code}); resume with --from {name}", file=sys.stderr)
            return code
        print(f"--- {name} done in {rows[-1]['seconds']}s", flush=True)
    if raw_state() != before:
        print("ERROR: BGL.log changed during the run", file=sys.stderr)
        return 2
    print(f"{len(rows)} stage(s) finished. Runtime table: {RUNTIME_CSV}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

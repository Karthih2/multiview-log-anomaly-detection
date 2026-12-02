"""Record what produced the saved BGL results: data fingerprint, package versions, file hashes.

    python scripts/run_record.py      # writes results/runs/bgl_run_record.json
"""
import hashlib
import json
import platform
import sys
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from logsight_run import engine_hash  # noqa: E402

PACKAGES = ("numpy", "pandas", "scipy", "scikit-learn", "hmmlearn", "drain3", "sentence-transformers",
            "torch", "transformers", "pyarrow")
FILES = ("data/raw/bgl/BGL.log", "data/processed/bgl/v2_scores.parquet", "results/runs/bgl_frozen_config.json",
         "results/tables/bgl/main_results_v2.csv", "results/tables/bgl/seen_unseen_v2.csv")


def sha256(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else _chunked(f)


def _chunked(f) -> str:
    h = hashlib.sha256()
    for block in iter(lambda: f.read(1 << 20), b""):
        h.update(block)
    return h.hexdigest()


def main() -> None:
    frozen = json.loads((HERE / "results/runs/bgl_frozen_config.json").read_text())
    record = {
        "recorded_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "note": "written after the evaluation, on the same machine and environment",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "packages": {p: version(p) for p in PACKAGES},
        "embedding_model": "all-MiniLM-L6-v2",
        "engine_sha256": engine_hash(),
        "engine_matches_frozen_config": engine_hash() == frozen["engine_sha256"],
        "files": {name: {"bytes": (HERE / name).stat().st_size, "sha256": sha256(HERE / name)} for name in FILES},
    }
    (HERE / "results/runs/bgl_run_record.json").write_text(json.dumps(record, indent=2))
    print(json.dumps(record, indent=2))


if __name__ == "__main__":
    main()

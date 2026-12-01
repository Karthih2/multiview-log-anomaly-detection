"""Run manifest: provenance and settings of one full BGL pipeline run."""
import hashlib
import platform
import sys
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version

import joblib
import pandas as pd

from .data import SPLITS, load_bounds
from .drain import DRAIN_CONFIG
from .pipeline import PROCESSED, RAW, TABLES

PACKAGES = ["numpy", "pandas", "pyarrow", "scikit-learn", "scipy", "joblib", "hmmlearn", "drain3",
            "sentence-transformers", "torch", "transformers"]


def sha256_file(path, block: int = 1 << 24) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(block), b""):
            h.update(chunk)
    return h.hexdigest()


def kv(table: str) -> dict:
    return pd.read_csv(TABLES / f"{table}.csv").set_index("metric")["value"].to_dict()


def pkg_version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:
        return "not installed"


def build() -> pd.DataFrame:
    audit, dup = kv("bgl_data_audit"), kv("bgl_duplicate_policy")
    load = lambda n: joblib.load(PROCESSED / n)  # trusted: artifacts written locally by this pipeline
    st, se, tm, fu = (load(f"bgl_{n}.joblib") for n in
                      ("structural_models", "semantic_model", "temporal_models", "fusion_calibration"))
    rows = [("dataset", "filename", RAW.name), ("dataset", "size_bytes", RAW.stat().st_size),
            ("dataset", "sha256", sha256_file(RAW)),
            ("counts", "raw_lines", audit["raw_lines"]), ("counts", "cleaned_rows", audit["cleaned_rows"]),
            ("counts", "malformed_or_removed_rows", int(audit["malformed_rows"]) + int(audit["removed_after_parse"])),
            ("duplicates", "policy", dup["policy"]), ("duplicates", "duplicate_groups", dup["duplicate_groups"]),
            ("duplicates", "extra_copies", dup["extra_copies"]), ("duplicates", "rows_after", dup["rows_after"])]
    for s, (a, b) in load_bounds().items():
        sp = pd.read_csv(TABLES / "bgl_split_summary.csv").set_index("split").loc[s]
        rows += [("split", f"{s}_rows", b - a), ("split", f"{s}_timestamp_min", sp["timestamp_min"]),
                 ("split", f"{s}_timestamp_max", sp["timestamp_max"])]
    rows += [("drain3", k, v) for k, v in DRAIN_CONFIG.items()]
    rows += [("structural", "IsolationForest", st["meta"]["if_params"]), ("structural", "LocalOutlierFactor", st["meta"]["lof_params"]),
             ("semantic", "encoder", f'{se["meta"]["model_name"]} dim={se["meta"]["dim"]}'),
             ("semantic", "KMeans", f'k={se["meta"]["k"]} seed={se["meta"]["seed"]}'),
             ("temporal", "BigramMarkov", f'laplace_alpha={tm["meta"]["bigram_alpha"]}'),
             ("temporal", "CategoricalHMM", f'states={tm["meta"]["hmm_states"]} iter={tm["meta"]["hmm_iter"]} oov_floor={tm["meta"]["oov_floor"]}'),
             ("temporal", "windows_s", tm["meta"]["windows_s"]), ("temporal", "baseline", "rows strictly before i"),
             ("fusion", "calibration", "train empirical CDF mid-rank"), ("fusion", "reliability", fu["params"]),
             ("fusion", "threshold", fu["meta"]["threshold_params"]), ("fusion", "methods", fu["meta"]["methods"]),
             ("seeds", "isolation_forest", st["meta"]["if_params"]["random_state"]), ("seeds", "kmeans", se["meta"]["seed"]),
             ("seeds", "hmm", tm["meta"]["seed"])]
    rows += [("package", p, pkg_version(p)) for p in PACKAGES]
    rows += [("environment", "os", platform.platform()), ("environment", "python", sys.version.replace("\n", " ")),
             ("environment", "executed_utc", datetime.now(timezone.utc).isoformat(timespec="seconds"))]
    return pd.DataFrame(rows, columns=["section", "key", "value"]).astype({"value": str})


def run() -> pd.DataFrame:
    t = build()
    t.to_csv(TABLES / "bgl_run_manifest.csv", index=False)
    return t


if __name__ == "__main__":
    run()

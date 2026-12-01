"""Fresh-process readiness verification from saved files.
  python -m bgl_prep.verify_readiness          # pass 1: files, schemas, alignment, provenance
  python -m bgl_prep.verify_readiness --deep   # adds real-data strict past-only perturbation checks
"""
import sys

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from . import duplicates, fusion, temporal
from .data import SPLITS, load_bounds
from .manifest import kv, sha256_file
from .pipeline import PROCESSED, RAW, TABLES
from .threshold import causal_threshold

REQUIRED = ["bgl_cleaned", "bgl_parsed", "bgl_structural_features", "bgl_structural_raw_scores",
            "bgl_semantic_raw_scores", "bgl_temporal_features", "bgl_temporal_raw_scores",
            "bgl_calibrated_view_scores", "bgl_fusion_scores", "bgl_fusion_weights", "bgl_threshold_outputs"]
STAGES = ["ingest", "duplicates", "parse", "structural", "semantic", "temporal", "fusion", "manifest"]
CLEANED_COLS = ["row_id", "unix_ts", "date", "node", "node_repeat", "type", "component", "level", "content", "timestamp"]


def main(deep: bool) -> int:
    errs: list[str] = []

    def check(ok, msg):
        print(("PASS " if ok else "FAIL ") + msg)
        if not ok:
            errs.append(msg)

    check(all((PROCESSED / f"{n}.parquet").exists() for n in REQUIRED) and (PROCESSED / "split_indices.json").exists(),
          "all required evaluation inputs exist")
    check(pq.read_schema(PROCESSED / "bgl_cleaned.parquet").names == CLEANED_COLS, "cleaned schema has no ground-truth column")
    for n in REQUIRED:
        names = pq.read_schema(PROCESSED / f"{n}.parquet").names
        check(not any("label" in c or "anomal" in c for c in names), f"{n}: no label/anomaly columns")
    mal = TABLES / "bgl_malformed_rows.csv"
    if mal.exists():
        check(list(pd.read_csv(mal, nrows=1).columns) == ["row_id", "reason", "raw_line"], "malformed csv schema (field 0 not stored)")

    bounds = load_bounds()
    n, te = bounds["test"][1], bounds["train"][1]
    ids = pd.read_parquet(PROCESSED / "bgl_cleaned.parquet", columns=["row_id"])["row_id"].to_numpy()
    exp = np.empty(n, dtype=object)
    for k in SPLITS:
        exp[bounds[k][0]:bounds[k][1]] = k
    for nme in REQUIRED[1:]:
        d = pd.read_parquet(PROCESSED / f"{nme}.parquet", columns=["row_id", "split"])
        check(len(d) == n and np.array_equal(d["row_id"].to_numpy(), ids) and (d["split"].astype(str).to_numpy() == exp).all(),
              f"{nme}: row_id and split match Section 1")

    man = pd.read_csv(TABLES / "bgl_run_manifest.csv", dtype=str).set_index(["section", "key"])["value"]
    check(man[("dataset", "sha256")] == sha256_file(RAW), "BGL.log SHA-256 equals manifest (raw data unchanged)")
    check(int(man[("dataset", "size_bytes")]) == RAW.stat().st_size, "BGL.log size equals manifest")
    check(int(man[("counts", "cleaned_rows")]) == n, "manifest cleaned_rows == data")
    check(all(("environment", k) in man.index for k in ("os", "python", "executed_utc")) and
          all(("package", p) in man.index for p in ("numpy", "pandas", "scikit-learn", "hmmlearn", "drain3")), "manifest environment/packages")
    cleaned = pd.read_parquet(PROCESSED / "bgl_cleaned.parquet")
    ref = duplicates.policy_table(cleaned, bounds).set_index("metric")["value"].astype(str)
    saved = kv("bgl_duplicate_policy")
    check(all(str(saved[k]) == ref[k] for k in ref.index), "duplicate-policy table equals independent recount")
    check(str(saved["policy"]) == "preserve" and int(saved["rows_after"]) == n, "duplicate policy preserve: no rows removed")
    rt = pd.read_csv(TABLES / "bgl_stage_runtime.csv")
    check(set(rt["stage"]) == set(STAGES) and (rt["exit_code"] == 0).all(), "stage runtime table: 8 stages, all exit 0")

    if deep:
        ts = cleaned["timestamp"].to_numpy("datetime64[ns]").astype("int64")
        tf = pd.read_parquet(PROCESSED / "bgl_temporal_features.parquet")
        full = temporal.causal_features(ts)
        cols = list(full.columns)
        check(np.allclose(full.to_numpy(), tf[cols].to_numpy()), "saved temporal features == strict recomputation")
        ones = pd.Series(1.0, index=pd.DatetimeIndex(cleaned["timestamp"]))
        dup = cleaned["timestamp"].duplicated(keep=False).to_numpy()
        ok = ~np.concatenate([[True], dup[:-1]])  # skip rows whose anchor row shares a timestamp
        for w in temporal.WINDOWS_S:
            pdf = ones.rolling(f"{w}s", closed="both").sum().to_numpy()  # window ending at row i-1's time
            exp_cnt = np.concatenate([[0.0], pdf[:-1]])
            check((exp_cnt[ok] == tf[f"rolling_count_{w}s"].to_numpy()[ok]).all(), f"pandas rolling({w}s) at row i-1 == count at row i")
        rng = np.random.default_rng(7)
        base = [c for c in cols if c != "inter_arrival_s"]
        for i in rng.choice(np.arange(10, n - 2), 4, replace=False):
            ts2 = ts.copy()
            ts2[i] += (ts[i + 1] - ts[i]) // 2
            f2 = temporal.causal_features(ts2)
            check(np.allclose(f2.iloc[:i + 1][base].to_numpy(), tf.iloc[:i + 1][base].to_numpy()),
                  f"row {i}: moving row i leaves its temporal baseline unchanged")
        ia = tf["inter_arrival_s"].to_numpy()
        for i in rng.choice(np.arange(200, n), 3, replace=False):
            ia2 = ia.copy()
            ia2[i] *= 1000
            check(fusion.timing_instability(ia2)[i] == fusion.timing_instability(ia)[i], f"row {i}: timing stability excludes row i")
        th = pd.read_parquet(PROCESSED / "bgl_threshold_outputs.parquet")
        fus = pd.read_parquet(PROCESSED / "bgl_fusion_scores.parquet")
        for meth in fusion.METHODS:
            x = fus[meth].to_numpy()
            for i in rng.choice(np.arange(20_000, n), 2, replace=False):
                lo = i - 12_000
                s1, s2 = x[lo:i + 1].copy(), x[lo:i + 1].copy()
                s2[-1] = 1e6  # change row i itself
                t1, t2 = causal_threshold(s1)[0][-1], causal_threshold(s2)[0][-1]
                check(t1 == t2 and np.isclose(t1, th[f"{meth}_threshold"].to_numpy()[i]),
                      f"{meth} row {i}: threshold ignores row i and matches saved value")
    print("RESULT:", "FAILED" if errs else "ALL PASSED")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main("--deep" in sys.argv))

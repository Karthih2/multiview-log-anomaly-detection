"""Fresh-process verification of Section 4.
  python -m bgl_prep.verify_fusion            # pass 1: reopen saved outputs from disk
  python -m bgl_prep.verify_fusion --alter    # pass 2: alter only val/test inputs, prove train side unchanged
"""
import sys

import joblib
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from . import fusion
from .data import SPLITS, load_bounds
from .fusion_run import load_inputs
from .pipeline import PROCESSED, TABLES
from .threshold import causal_threshold

FILES = ["bgl_calibrated_view_scores", "bgl_fusion_scores", "bgl_fusion_weights", "bgl_threshold_outputs"]
TABLE_FILES = ["bgl_score_calibration_summary", "bgl_fusion_summary", "bgl_fusion_weight_summary", "bgl_threshold_summary"]


def reporter():
    errs: list[str] = []

    def check(ok, msg):
        print(("PASS " if ok else "FAIL ") + msg)
        if not ok:
            errs.append(msg)
    return errs, check


def same(a, b) -> bool:
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, np.ndarray):
        return np.array_equal(a, b)
    return a == b


def pass_disk() -> int:
    errs, check = reporter()
    bounds = load_bounds()
    n, te = bounds["test"][1], bounds["train"][1]
    exp_split = np.empty(n, dtype=object)
    for k in SPLITS:
        exp_split[bounds[k][0]:bounds[k][1]] = k
    ref = pd.read_parquet(PROCESSED / "bgl_structural_raw_scores.parquet", columns=["row_id", "split"])
    dfs = {}
    for f in FILES:
        names = pq.read_schema(PROCESSED / f"{f}.parquet").names
        check(not any("label" in c or "anomal" in c for c in names), f"{f}: no label/anomaly columns")
        dfs[f] = pd.read_parquet(PROCESSED / f"{f}.parquet")
        check(len(dfs[f]) == n, f"{f}: row count {n}")
        check(dfs[f]["row_id"].equals(ref["row_id"]), f"{f}: row order == Section 2/3 order")
        check((dfs[f]["split"].astype(str).to_numpy() == exp_split).all(), f"{f}: split alignment == split_indices.json")
    cal, fus, w, th = (dfs[f] for f in FILES)
    art = joblib.load(PROCESSED / "bgl_fusion_calibration.joblib")  # trusted: written locally by fusion_run
    num = lambda d: d.drop(columns=["row_id", "split"]).select_dtypes("number")
    check(np.isfinite(num(cal).to_numpy()).all() and np.isfinite(num(fus).to_numpy()).all() and np.isfinite(num(w).to_numpy()).all(),
          "calibrated scores, fusion scores, weights finite")
    check(((num(cal) >= 0) & (num(cal) <= 1)).all().all() and ((num(fus) >= 0) & (num(fus) <= 1)).all().all(), "scores within [0,1]")
    ws = w[["w_structural", "w_semantic", "w_temporal"]]
    check((ws >= 0).all().all() and np.allclose(ws.sum(axis=1), 1.0, atol=1e-12), "weights non-negative, sum to 1 per row")
    check(np.allclose(fus["equal"], cal[["view_structural", "view_semantic", "view_temporal"]].sum(axis=1) / 3, rtol=0, atol=1e-15),
          "equal fusion == mean of 3 views")
    check(np.allclose(fus["reliability"], (cal[["view_structural", "view_semantic", "view_temporal"]].to_numpy() * ws.to_numpy()).sum(axis=1), atol=1e-12),
          "reliability fusion == weighted views")
    m = art["meta"]
    check(m["fit_split"] == "train" and m["n_fit_rows"] == te and art["params"]["n_fit_rows"] == te, "metadata: fitted on train rows only")
    check(all(c["n_train"] == te for c in art["calibration"].values()), "every calibration fitted on exactly the train rows")
    check(all(c["method"].startswith("train empirical CDF") and "higher_is_anomalous_raw" in c for c in art["calibration"].values()),
          "calibration methods and directions recorded")
    train_cal = cal.iloc[:te]
    check(all(abs(train_cal[k].mean() - 0.5) < 1e-6 for k in art["calibration"]), "train calibrated mean == 0.5 (train-fitted mid-rank)")
    inp = load_inputs()
    check((inp["row_id"].to_numpy() == dfs[FILES[0]]["row_id"].to_numpy()).all(), "inputs aligned with outputs")
    for meth in fusion.METHODS:
        t, f = th[f"{meth}_threshold"].to_numpy(), th[f"{meth}_flag"].to_numpy()
        t2, f2 = causal_threshold(fus[meth].to_numpy())
        check(np.array_equal(f, f2) and np.allclose(t, t2, equal_nan=True), f"{meth}: thresholds/flags == causal recomputation")
        k = 150_000
        t3, f3 = causal_threshold(fus[meth].to_numpy()[:k])
        check(np.allclose(t[:k], t3, equal_nan=True) and np.array_equal(f[:k], f3), f"{meth}: first {k} rows alone reproduce thresholds (no future rows)")
        check(not f[np.isnan(t)].any(), f"{meth}: no flag without a threshold")
    full = fusion.compute_all(inp, te)
    check(np.allclose(full["fusion"].to_numpy(), fus[list(fusion.METHODS)].to_numpy(), atol=1e-12), "full recompute from raw inputs reproduces fusion scores")
    check(same(full["artifacts"]["calibration"], art["calibration"]), "recomputed calibration == saved artifact")
    check(all((TABLES / f"{t}.csv").exists() for t in TABLE_FILES) and not list(TABLES.glob("*.md")), "4 tables present, no markdown results")
    print("RESULT:", "FAILED" if errs else "ALL PASSED")
    return 1 if errs else 0


def pass_alter() -> int:
    """Alter ONLY validation/test inputs (real data), recompute, compare with saved outputs on train rows."""
    errs, check = reporter()
    te = load_bounds()["train"][1]
    inp = load_inputs()
    saved = {f: pd.read_parquet(PROCESSED / f"{f}.parquet") for f in FILES}
    art = joblib.load(PROCESSED / "bgl_fusion_calibration.joblib")  # trusted: written locally by fusion_run
    alt = inp.copy()
    rng = np.random.default_rng(123)
    for c in fusion.RAW_COLS + ["inter_arrival_s"]:
        v = alt[c].to_numpy().copy()
        v[te:] = rng.permutation(v[te:]) * 3.0 + rng.normal(size=len(v) - te)  # scramble + shift future rows
        alt[c] = v
    alt["nearest_prototype"] = np.where(np.arange(len(alt)) >= te, 0, alt["nearest_prototype"])
    alt["train_template_count"] = np.where(np.arange(len(alt)) >= te, 0, alt["train_template_count"])
    check(not np.array_equal(alt["temporal_hmm"].to_numpy()[te:], inp["temporal_hmm"].to_numpy()[te:]), "validation/test inputs were altered")
    check(np.array_equal(alt["temporal_hmm"].to_numpy()[:te], inp["temporal_hmm"].to_numpy()[:te]), "train inputs untouched")
    out = fusion.compute_all(alt, te)
    check(same(out["artifacts"]["calibration"], art["calibration"]), "training calibration identical")
    check(same(out["artifacts"]["reliability"], art["reliability"]), "reliability parameters identical")
    check(same(out["artifacts"]["rank"], art["rank"]), "rank-fusion parameters identical")
    pairs = [("calibrated", FILES[0]), ("fusion", FILES[1]), ("weights", FILES[2])]
    for key, f in pairs:
        a = out[key].iloc[:te].to_numpy(dtype="float64")
        b = saved[f].iloc[:te].drop(columns=["row_id", "split"]).to_numpy(dtype="float64")
        check(np.array_equal(a, b), f"train rows of {f} identical")
    th = saved[FILES[3]]
    for meth in fusion.METHODS:
        check(np.allclose(out["thresholds"][f"{meth}_threshold"].to_numpy()[:te], th[f"{meth}_threshold"].to_numpy()[:te], equal_nan=True)
              and np.array_equal(out["thresholds"][f"{meth}_flag"].to_numpy()[:te], th[f"{meth}_flag"].to_numpy()[:te]),
              f"train-row thresholds/flags identical ({meth})")
    check(not np.allclose(out["fusion"]["equal"].to_numpy()[te:], saved[FILES[1]]["equal"].to_numpy()[te:]), "validation/test outputs did change")
    print("RESULT:", "FAILED" if errs else "ALL PASSED")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(pass_alter() if "--alter" in sys.argv else pass_disk())

import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bgl_prep.threshold import causal_threshold  # noqa: E402
from evaluation import bgl_selection as bs  # noqa: E402
from evaluation.run_bgl_evaluation import sample_errors  # noqa: E402

N, TE, VE = 3000, 1800, 2400
GRID = {"window": (50, 100), "min_periods": (10, 20), "k": (2.0, 3.0), "min_scale": (0.01, 0.05)}


def synth(seed=0):
    r = np.random.default_rng(seed)
    y = r.random(N) < 0.06
    v = {n: np.clip(r.uniform(0, 1, N) * 0.7 + 0.3 * y * r.uniform(0.3, 1, N), 0, 1) for n in bs.VIEWS}
    s = pd.DataFrame({f"view_{n}": v[n] for n in bs.VIEWS})
    for n in bs.VIEWS:
        s[n] = v[n]
    s["equal"] = np.mean([v[n] for n in bs.VIEWS], axis=0)
    s["rank"] = pd.Series(s["equal"]).rank(pct=True).to_numpy()
    s["reliability"] = 0.5 * v["structural"] + 0.3 * v["semantic"] + 0.2 * v["temporal"]
    seen = r.random(N) < 0.7
    return s, y, seen


def run(s, y, seen, cfg=None):
    return bs.evaluate(s, y, seen, TE, VE, cfg=cfg, grid=GRID)


def same_cfg(a, b):
    return a["static_weights"] == b["static_weights"] and a["thresholds"] == b["thresholds"]


def test_simplex_grid_is_small_deterministic_and_sums_to_one():
    g = bs.simplex_grid()
    assert len(g) == 66 and g == bs.simplex_grid() and all(abs(sum(w) - 1) < 1e-12 and min(w) >= 0 for w in g)


def test_changing_test_labels_or_test_scores_cannot_alter_selection_or_predictions():
    s, y, seen = synth()
    cfg, sel, preds, met, _ = run(s, y, seen)
    y2 = y.copy(); y2[VE:] = ~y2[VE:]  # flip every test label
    cfg2, _, preds2, met2, _ = run(s, y2, seen)
    assert same_cfg(cfg, cfg2)
    pd.testing.assert_frame_equal(preds.drop(columns="y_true"), preds2.drop(columns="y_true"))
    v1, v2 = met[met["split"] == "validation"], met2[met2["split"] == "validation"]
    pd.testing.assert_frame_equal(v1.drop(columns="runtime_seconds"), v2.drop(columns="runtime_seconds"))
    t1, t2 = met[met["split"] == "test"], met2[met2["split"] == "test"]
    assert not np.allclose(t1["f1"], t2["f1"])  # only final test metrics move
    s3 = s.copy(); s3.iloc[VE:] = np.random.default_rng(5).uniform(0, 1, (N - VE, s.shape[1]))
    assert same_cfg(cfg, run(s3, y, seen)[0])  # selection never sees test scores either


def test_selection_function_takes_validation_slice_only():
    s, y, _ = synth()
    sel = bs.select_configuration(s.iloc[:VE], y[TE:VE], TE, VE, GRID)
    full = bs.evaluate(s, y, np.ones(N, bool), TE, VE, grid=GRID)[0]
    assert sel["static_weights"] == full["static_weights"] and sel["thresholds"] == full["thresholds"]
    try:
        bs.select_configuration(s, y[TE:VE], TE, VE, GRID)  # rows beyond validation are rejected
        raise RuntimeError("accepted test rows")
    except AssertionError:
        pass


def test_selection_rules_pr_auc_for_weights_and_f1_for_thresholds():
    s, y, _ = synth()
    sel = bs.select_configuration(s.iloc[:VE], y[TE:VE], TE, VE, GRID)
    wt = sel["weight_table"]
    assert wt.loc[wt["selected"], "val_pr_auc"].iat[0] == wt["val_pr_auc"].max() and wt["selected"].sum() == 1
    for m, t in sel["threshold_table"].groupby("method"):
        pick = t[t["selected"]].iloc[0]
        assert pick["f1"] == t["f1"].max() and pick["flagged_rows"] == t[t["f1"] == t["f1"].max()]["flagged_rows"].min()


def test_test_metrics_use_locked_configuration():
    s, y, seen = synth()
    cfg, _, preds, met, _ = run(s, y, seen)
    cfg = json.loads(json.dumps(cfg))  # lock round-trip
    _, _, preds2, met2, _ = run(s, y, seen, cfg=cfg)
    pd.testing.assert_frame_equal(preds, preds2)
    w = np.array([cfg["static_weights"][n] for n in bs.VIEWS])
    for m in bs.METHODS:
        x = s[[f"view_{n}" for n in bs.VIEWS]].to_numpy() @ w if m == "static" else s[m].to_numpy()
        p = cfg["thresholds"][m]
        _, flag = causal_threshold(x, p["window"], p["k"], p["min_periods"], p["min_scale"])
        row = met[(met["method"] == m) & (met["split"] == "test")].iloc[0]
        assert row["flagged_rows"] == int(flag[VE:].sum()) and row["window"] == p["window"] and row["k"] == p["k"]


def test_thresholds_use_only_earlier_rows_including_test_stream():
    s, y, seen = synth()
    cfg, *_ = run(s, y, seen)
    base = bs.evaluate_locked(cfg, s, y, seen, TE, VE)[0]
    s2 = s.copy(); s2.iloc[2700:] = 0.99  # future test rows only
    alt = bs.evaluate_locked(cfg, s2, y, seen, TE, VE)[0]
    i = 2700 - TE
    for m in bs.METHODS:
        np.testing.assert_array_equal(base[f"{m}_threshold"].to_numpy()[:i + 1], alt[f"{m}_threshold"].to_numpy()[:i + 1])


def test_prediction_rows_align_with_split_boundaries():
    s, y, seen = synth()
    _, _, preds, met, sm = run(s, y, seen)
    assert len(preds) == N - TE and (preds["split"].iloc[:VE - TE] == "validation").all() and (preds["split"].iloc[VE - TE:] == "test").all()
    assert preds["y_true"].to_numpy().tolist() == y[TE:].tolist() and set(met["split"]) == {"validation", "test"}
    assert set(met["method"]) == set(bs.METHODS) and {"seen", "unseen"} == set(sm["template_group"])
    rows = met.groupby(["method", "split"])["rows"].first().unstack()
    assert (rows["validation"] == VE - TE).all() and (rows["test"] == N - VE).all()


def test_seen_membership_uses_training_templates_only():
    tid = np.random.default_rng(1).integers(0, 40, N)
    m1 = bs.seen_mask(tid, TE)
    tid2 = tid.copy(); tid2[TE:] = np.random.default_rng(2).integers(0, 1000, N - TE)
    m2 = bs.seen_mask(tid2, TE)
    assert (m1[:TE] == m2[:TE]).all() and m1[:TE].all()
    assert set(np.unique(tid[:TE])) == set(tid[m1])  # a template is "seen" iff it occurs in train


def test_error_analysis_rows_match_predictions():
    s, y, seen = synth()
    _, _, preds, _, _ = run(s, y, seen)
    picks = sample_errors(preds, k=5)
    assert picks and len(picks) <= len(bs.METHODS) * 2 * 5 and picks == sample_errors(preds, k=5)
    for kind, m, i in picks:
        assert preds["split"].iat[i] == "test" and bool(preds[f"{m}_pred"].iat[i]) == (kind == "false_positive")
        assert bool(preds["y_true"].iat[i]) == (kind == "false_negative")


def test_no_labels_read_outside_evaluation():
    forbidden = r"read_raw_labels|load_labels|label_raw|is_anomaly"
    paths = [p for p in (ROOT / "bgl_prep").glob("*.py") if not p.name.startswith("verify")] + [ROOT / "run_pipeline.py"]
    for p in paths:
        assert not re.search(forbidden, p.read_text()), p.name
    for nb in sorted((ROOT / "notebooks").glob("0[3-7]_*.ipynb")):
        code = "\n".join("".join(c["source"]) for c in json.loads(nb.read_text(encoding="utf-8"))["cells"] if c["cell_type"] == "code")
        assert not re.search(forbidden, code), nb.name
    users = [p.name for p in ROOT.rglob("*.py") if ".venv" not in p.parts and "read_raw_labels" in p.read_text(encoding="utf-8", errors="ignore") and p.name != "test_bgl_evaluation.py"]
    assert set(users) == {"bgl_label_distribution.py", "bgl_data.py"}, users

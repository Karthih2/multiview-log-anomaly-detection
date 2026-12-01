import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bgl_prep import calibrate, fusion  # noqa: E402
from bgl_prep.threshold import causal_threshold  # noqa: E402

N, TRAIN_END = 3000, 1800


def synth(seed=0) -> pd.DataFrame:
    r = np.random.default_rng(seed)
    cnt = r.integers(1, 200, N)
    cnt[TRAIN_END::7] = 0  # unseen-in-train templates
    return pd.DataFrame({
        "row_id": np.arange(N), "split": ["train"] * TRAIN_END + ["validation"] * (N - TRAIN_END),
        "structural_if": -r.uniform(0.35, 0.8, N), "structural_lof": -r.uniform(1, 3, N),
        "semantic_dist": r.gamma(2, 0.2, N), "nearest_prototype": r.integers(0, 8, N),
        "temporal_freq": r.uniform(0, 8, N), "temporal_bigram": r.exponential(2, N),
        "temporal_hmm": r.exponential(1.5, N), "train_template_count": cnt,
        "inter_arrival_s": r.exponential(5, N)})


def alter_future(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    r = np.random.default_rng(99)
    for c in fusion.RAW_COLS + ["inter_arrival_s"]:
        d.loc[TRAIN_END:, c] = r.normal(50, 40, N - TRAIN_END) * (1 if c != "inter_arrival_s" else 0) + (
            r.uniform(0, 1e4, N - TRAIN_END) if c == "inter_arrival_s" else 0)
    d.loc[TRAIN_END:, "nearest_prototype"] = 7
    d.loc[TRAIN_END:, "train_template_count"] = 0
    return d


def same(a, b):
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, np.ndarray):
        return np.array_equal(a, b)
    return a == b


def test_calibration_fitted_from_train_only():
    d = synth()
    raw = {c: d[c].to_numpy() for c in fusion.RAW_COLS}
    m1 = calibrate.fit_scores(raw, TRAIN_END)
    raw2 = {c: alter_future(d)[c].to_numpy() for c in fusion.RAW_COLS}
    m2 = calibrate.fit_scores(raw2, TRAIN_END)
    assert same(m1, m2)
    assert all(m["n_train"] == TRAIN_END for m in m1.values())
    assert m1["structural_if"]["flipped"] and not m1["semantic_dist"]["flipped"]  # one direction: higher=anomalous
    cal = calibrate.apply_scores(m1, raw)
    assert abs(cal["semantic_dist"][:TRAIN_END].mean() - 0.5) < 1e-9  # mid-rank percentile property
    assert np.isclose(calibrate.apply_ecdf(m1["semantic_dist"], np.array([1e9]))[0], 1.0)  # saturates beyond train


def test_val_test_changes_cannot_alter_train_outputs_or_parameters():
    d = synth()
    a, b = fusion.compute_all(d, TRAIN_END), fusion.compute_all(alter_future(d), TRAIN_END)
    assert same(a["artifacts"], b["artifacts"])
    for k in ("calibrated", "fusion", "weights"):
        pd.testing.assert_frame_equal(a[k].iloc[:TRAIN_END], b[k].iloc[:TRAIN_END])
    pd.testing.assert_frame_equal(a["thresholds"].iloc[:TRAIN_END], b["thresholds"].iloc[:TRAIN_END])
    assert not a["fusion"].iloc[TRAIN_END:].equals(b["fusion"].iloc[TRAIN_END:])


def test_scores_finite_and_row_aligned():
    d = synth()
    out = fusion.compute_all(d, TRAIN_END)
    for k in ("calibrated", "fusion", "weights"):
        assert len(out[k]) == N and np.isfinite(out[k].to_numpy(dtype="float64")).all()
    assert len(out["thresholds"]) == N
    th = out["thresholds"]
    for m in fusion.METHODS:
        assert th[f"{m}_flag"].dtype == bool and not th.loc[th[f"{m}_threshold"].isna(), f"{m}_flag"].any()
    c = out["calibrated"]
    assert ((c >= 0) & (c <= 1)).all().all()


def test_equal_fusion_is_arithmetic_mean_of_three_views():
    out = fusion.compute_all(synth(), TRAIN_END)
    v = out["calibrated"][["view_structural", "view_semantic", "view_temporal"]].to_numpy()
    np.testing.assert_allclose(out["fusion"]["equal"].to_numpy(), v.sum(axis=1) / 3, rtol=0, atol=1e-15)
    cal = out["calibrated"]
    np.testing.assert_allclose(cal["view_structural"], (cal["structural_if"] + cal["structural_lof"]) / 2, atol=1e-15)
    np.testing.assert_allclose(cal["view_temporal"], (cal["temporal_freq"] + cal["temporal_bigram"] + cal["temporal_hmm"]) / 3, atol=1e-15)


def test_rank_fusion_uses_train_fitted_ranks_only():
    d = synth()
    views = fusion.view_scores(calibrate.apply_scores(
        calibrate.fit_scores({c: d[c].to_numpy() for c in fusion.RAW_COLS}, TRAIN_END),
        {c: d[c].to_numpy() for c in fusion.RAW_COLS}))
    m1 = fusion.fit_rank(views, TRAIN_END)
    v2 = views.copy()
    v2.loc[TRAIN_END:] = 0.987
    assert same(m1, fusion.fit_rank(v2, TRAIN_END))
    r = fusion.apply_rank(m1, views)
    assert abs(r[:TRAIN_END].mean() - 0.5) < 0.02 and ((r >= 0) & (r <= 1)).all()
    assert m1["stage2"]["n_train"] == TRAIN_END


def test_reliability_weights_valid():
    out = fusion.compute_all(synth(), TRAIN_END)
    w = out["weights"][["w_structural", "w_semantic", "w_temporal"]]
    assert np.isfinite(w.to_numpy()).all() and (w >= 0).all().all()
    np.testing.assert_allclose(w.sum(axis=1), 1.0, atol=1e-12)
    r = out["weights"][["r_structural", "r_semantic", "r_temporal"]]
    assert (r >= fusion.RELIABILITY_FLOOR - 1e-12).all().all() and (r <= 1).all().all()
    unseen = synth()["train_template_count"].to_numpy() == 0
    assert (r["r_structural"].to_numpy()[unseen] == fusion.RELIABILITY_FLOOR).all()  # no train support


def test_timing_instability_is_strictly_past_only():
    ia = np.random.default_rng(1).exponential(5, 500)
    full = fusion.timing_instability(ia)
    np.testing.assert_allclose(full[:200], fusion.timing_instability(ia[:200]))
    ia2 = ia.copy(); ia2[250:] *= 100  # row 250 and the future
    np.testing.assert_allclose(full[:251], fusion.timing_instability(ia2)[:251])  # row 250 itself unaffected


def brute_threshold(x, w, k, mp, ms):
    n = len(x)
    med = np.full(n, np.nan); dev = np.full(n, np.nan); thr = np.full(n, np.nan)
    for i in range(n):
        prev = x[max(0, i - w):i]
        if len(prev) >= mp:
            med[i] = np.median(prev)
            dev[i] = abs(x[i] - med[i])
        pd_ = dev[max(0, i - w):i]
        pd_ = pd_[~np.isnan(pd_)]
        if len(pd_) >= mp and not np.isnan(med[i]):
            thr[i] = med[i] + k * max(1.4826 * np.median(pd_), ms)
    return thr


def test_rolling_threshold_uses_only_earlier_rows():
    x = np.random.default_rng(3).uniform(0, 1, 400)
    thr, flag = causal_threshold(x, window=30, k=3, min_periods=8, min_scale=0.01)
    np.testing.assert_allclose(thr, brute_threshold(x, 30, 3, 8, 0.01), equal_nan=True)
    assert np.isnan(thr[:8]).all() and not flag[np.isnan(thr)].any()
    for i in (50, 200, 399):
        x2 = x.copy(); x2[i:] = 1e6  # row i and the future
        t2, _ = causal_threshold(x2, window=30, k=3, min_periods=8, min_scale=0.01)
        np.testing.assert_allclose(thr[:i + 1], t2[:i + 1], equal_nan=True)  # threshold at i unaffected by x[i]
    assert flag.dtype == bool and (flag == (x > np.nan_to_num(thr, nan=np.inf))).all()


def test_no_labels_in_section4_modules_or_outputs():
    for f in ["calibrate", "fusion", "threshold", "fusion_run"]:
        assert not re.search(r"label_raw|is_anomaly|\blabel\b", (ROOT / "bgl_prep" / f"{f}.py").read_text()), f
    # the verifier names these words only to assert their absence from output schemas
    assert not re.search(r"label_raw|is_anomaly", (ROOT / "bgl_prep" / "verify_fusion.py").read_text())
    out = fusion.compute_all(synth(), TRAIN_END)
    cols = [c for k in ("calibrated", "fusion", "weights", "thresholds") for c in out[k].columns]
    assert not any("label" in c or "anomal" in c for c in cols)
    import pyarrow.parquet as pq
    for n in ["bgl_calibrated_view_scores", "bgl_fusion_scores", "bgl_fusion_weights", "bgl_threshold_outputs"]:
        pf = ROOT / "data/processed" / f"{n}.parquet"
        if pf.exists():
            assert not any("label" in c or "anomal" in c for c in pq.read_schema(pf).names), n

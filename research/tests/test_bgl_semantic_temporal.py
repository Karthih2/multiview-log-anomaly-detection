import inspect
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bgl_prep import semantic, temporal  # noqa: E402

RNG = np.random.default_rng(0)


# ---------- semantic ----------
def sem_data(n_msgs=300, n_rows=2000, train_rows=1200):
    emb = RNG.normal(size=(n_msgs, 12)).astype("float32")
    codes = RNG.integers(0, n_msgs, n_rows).astype("int32")
    mask = np.arange(n_rows) < train_rows
    return emb, codes, mask


def test_unique_messages_cache():
    uniq, codes = semantic.unique_messages(["a", "b", "a", "c", "b"])
    assert uniq == ["a", "b", "c"] and codes.tolist() == [0, 1, 0, 2, 1]
    calls = []
    emb = semantic.embed_unique(uniq, lambda m: calls.append(len(m)) or np.ones((len(m), 4)))
    assert calls == [3] and emb.shape == (3, 4)


def test_prototypes_fit_only_on_train_embeddings():
    emb, codes, mask = sem_data()
    train_codes = set(codes[mask])
    only_val = sorted(set(codes[~mask]) - train_codes)
    assert only_val
    p1 = semantic.fit_prototypes(emb, codes, mask, k=8)
    emb2 = emb.copy()
    emb2[only_val] += 100.0  # wreck val-only messages
    p2 = semantic.fit_prototypes(emb2, codes, mask, k=8)
    np.testing.assert_array_equal(p1["kmeans"].cluster_centers_, p2["kmeans"].cluster_centers_)
    assert p1["meta"]["n_fit_unique"] == len(train_codes) and p1["meta"]["n_fit_rows"] == mask.sum()
    assert p1["meta"]["fit_split"] == "train"


def test_val_test_changes_cannot_alter_train_scores_or_prototypes():
    emb, codes, mask = sem_data()
    p = semantic.fit_prototypes(emb, codes, mask, k=8)
    base = semantic.score_embeddings(p, emb)
    emb2 = emb.copy()
    only_val = sorted(set(codes[~mask]) - set(codes[mask]))
    emb2[only_val] = RNG.normal(size=(len(only_val), 12)) * 50
    p2 = semantic.fit_prototypes(emb2, codes, mask, k=8)
    new = semantic.score_embeddings(p2, emb2)
    tr = sorted(set(codes[mask]))
    pd.testing.assert_frame_equal(base.iloc[tr].reset_index(drop=True), new.iloc[tr].reset_index(drop=True))
    assert (new.loc[only_val, "semantic_dist"].to_numpy() > base.loc[only_val, "semantic_dist"].to_numpy()).all()


def test_semantic_scores_are_raw_and_row_mapped():
    emb, codes, mask = sem_data()
    p = semantic.fit_prototypes(emb, codes, mask, k=8)
    u = semantic.score_embeddings(p, emb)
    rows = semantic.row_scores(u, codes, np.arange(len(codes)), ["train"] * len(codes))
    np.testing.assert_array_equal(rows["semantic_dist"].to_numpy(), u["semantic_dist"].to_numpy()[codes])
    d = p["kmeans"].transform(emb).min(axis=1)  # no normalization applied
    np.testing.assert_allclose(u["semantic_dist"], d, rtol=1e-5)
    assert ((u["semantic_cos"] <= 1 + 1e-6) & (u["semantic_cos"] >= -1 - 1e-6)).all()


# ---------- temporal ----------
def stream(n=600, n_templates=6):
    tid = RNG.integers(1, n_templates + 1, n)
    ts = (np.cumsum(RNG.exponential(5.0, n)) * 1e9).astype("int64")
    return tid, ts, np.arange(n)


def test_causal_features_known_values_strictly_before_i():
    ts = (np.array([0, 10, 20, 70]) * 1e9).astype("int64")
    f = temporal.causal_features(ts)
    assert f["rolling_count_60s"].tolist() == [0, 1, 2, 3]  # row i never counts itself
    assert f["rolling_count_600s"].tolist() == [0, 1, 2, 3]
    assert f["inter_arrival_s"].tolist() == [0, 10, 10, 50]
    assert f["burst_rate"].iloc[0] == 1.0 and np.isfinite(f.to_numpy()).all()
    g = temporal.causal_features((np.array([0, 100, 110]) * 1e9).astype("int64"))
    assert g["rolling_count_60s"].tolist() == [0, 1, 1]  # t=0 is outside the 60 s window before row 2


def test_rolling_features_are_strictly_past_only():
    _, ts, _ = stream()
    full = temporal.causal_features(ts)
    for m in (1, 50, 300):
        pd.testing.assert_frame_equal(full.iloc[:m].reset_index(drop=True), temporal.causal_features(ts[:m]))
    ts2 = ts.copy()
    ts2[300:] += 10**15  # alter row 300 and the future
    pd.testing.assert_frame_equal(full.iloc[:300], temporal.causal_features(ts2).iloc[:300])


def test_changing_row_i_cannot_alter_its_own_temporal_baseline():
    tid, ts, rid = stream()
    models = fit(tid, rid)
    base = temporal.causal_features(ts)
    f0, s0 = temporal.score_temporal(models, tid, ts)
    baseline = [c for c in base.columns if c != "inter_arrival_s"]
    for i in (5, 120, 420):
        ts2, tid2 = ts.copy(), tid.copy()
        ts2[i] += (ts[i + 1] - ts[i]) // 2  # move row i later, order kept
        tid2[i] = 999                       # and change its template
        f2, s2 = temporal.score_temporal(models, tid2, ts2)
        pd.testing.assert_frame_equal(f0.iloc[:i + 1][baseline], f2.iloc[:i + 1][baseline])  # incl. row i
        assert f0["inter_arrival_s"].iloc[i] != f2["inter_arrival_s"].iloc[i]  # only the observation moves
        assert s0["freq_baseline_score"].iloc[i] == s2["freq_baseline_score"].iloc[i]
        assert s0["hmm_surprise"].iloc[i] != s2["hmm_surprise"].iloc[i]  # event score still sees its own symbol


def fit(tid, rid, train_end=400):
    return temporal.fit_temporal(tid, rid, train_end)


def test_models_fit_only_train_rows():
    tid, ts, rid = stream()
    tid2 = tid.copy()
    tid2[400:] = RNG.integers(1, 40, len(tid2) - 400)  # val/test change, incl. new templates
    m1, m2 = fit(tid, rid), fit(tid2, rid)
    np.testing.assert_array_equal(m1["vocab"], m2["vocab"])
    np.testing.assert_array_equal(m1["bigram"]["counts"], m2["bigram"]["counts"])
    for k in ("startprob", "transmat", "emission"):
        np.testing.assert_array_equal(m1["hmm"][k], m2["hmm"][k])
    assert m1["meta"]["n_fit_rows"] == 400 and m1["meta"]["train_row_id_max"] == 399
    assert set(m1["vocab"]) == set(tid[:400])


def test_val_test_changes_cannot_alter_train_features_or_scores():
    tid, ts, rid = stream()
    models = fit(tid, rid)
    f1, s1 = temporal.score_temporal(models, tid, ts)
    tid2, ts2 = tid.copy(), ts.copy()
    tid2[400:] = 99
    ts2[400:] += 10**14
    f2, s2 = temporal.score_temporal(models, tid2, ts2)
    pd.testing.assert_frame_equal(f1.iloc[:400], f2.iloc[:400])
    pd.testing.assert_frame_equal(s1.iloc[:400], s2.iloc[:400])
    np.testing.assert_allclose(s1["freq_baseline_score"], np.log1p(f1["rolling_count_60s"]))  # raw, uncalibrated


def test_oov_templates_are_explicit_not_mapped_to_known():
    tid, ts, rid = stream(n_templates=5)
    tid[450:455] = 777
    models = fit(tid, rid)
    v = len(models["vocab"])
    sym = temporal.to_symbols(tid, models["vocab"])
    assert (sym[450:455] == v).all() and (sym[:400] < v).all() and models["n_symbols"] == v + 1
    feats, scores = temporal.score_temporal(models, tid, ts)
    assert feats["is_oov"].iloc[450:455].all() and not feats["is_oov"].iloc[:400].any()
    assert np.isfinite(scores.to_numpy()).all()
    c = models["bigram"]["counts"]
    assert c[:, v].sum() == 0 and c[v, :].sum() == 0  # OOV never observed in train
    prev = sym[449]
    exp = -np.log(1.0 / (c[prev].sum() + v + 1))
    assert abs(scores["bigram_surprise"].iloc[450] - exp) < 1e-9
    assert scores["hmm_surprise"].iloc[450] > scores["hmm_surprise"].iloc[:400].max()


def test_no_labels_in_semantic_or_temporal_inputs():
    for fn in (semantic.fit_prototypes, semantic.score_embeddings, temporal.fit_temporal,
               temporal.score_temporal, temporal.causal_features):
        assert not any("label" in p or "anomal" in p for p in inspect.signature(fn).parameters), fn
    for f in ["semantic", "semantic_run", "temporal", "temporal_run"]:
        src = (ROOT / "bgl_prep" / f"{f}.py").read_text()
        assert not re.search(r"label_raw|is_anomaly|\blabel\b", src), f
    from bgl_prep.data import INPUT_COLS
    assert not any("label" in c for c in INPUT_COLS)

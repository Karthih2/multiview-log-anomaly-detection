import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bgl_prep import data, structural  # noqa: E402
from bgl_prep.drain import WILDCARD, parse_frame  # noqa: E402


def frame(msgs, splits, levels=None, comps=None):
    n = len(msgs)
    return pd.DataFrame({
        "row_id": np.arange(n), "timestamp": pd.Timestamp("2005-06-01") + pd.to_timedelta(np.arange(n), "s"),
        "content": msgs, "split": pd.Categorical(splits, categories=list(data.SPLITS)),
        "level": levels or ["INFO"] * n, "component": comps or ["KERNEL"] * n, "type": ["RAS"] * n})


def synth(n_train=120, n_val=30, val_extra=True):
    train = [f"user u{i % 7} logged in from host{i}" if i % 3 else f"disk {i} failed hard now" for i in range(n_train)]
    val = [f"user u{i} logged in from host{i}" for i in range(n_val)]
    if val_extra:
        val += ["brand new kernel panic occurred here"] * 5
    msgs = train + val
    splits = ["train"] * n_train + ["validation"] * len(val)
    comps = ["KERNEL"] * n_train + ["KERNEL"] * (len(val) - 5) + ["ZZZ"] * 5 if val_extra else None
    return frame(msgs, splits, comps=comps)


def test_parse_requires_chronological_order():
    df = synth()
    with pytest.raises(AssertionError):
        parse_frame(df.iloc[::-1].reset_index(drop=True))


def test_parse_preserves_content_and_template_param_roundtrip():
    df = synth()
    out, bad = parse_frame(df)
    assert out["content"].tolist() == df["content"].tolist() and bad == 0
    assert out["template_id"].notna().all() and (out["param_count"] == out["params"].map(len)).all()
    for t, p, c in zip(out["template"], out["params"], out["content"]):
        it = iter(p)
        assert [next(it) if tok == WILDCARD else tok for tok in t.split()] == c.split()
    assert out["param_count"].max() >= 1


def test_template_ids_assigned_in_first_seen_order():
    out, _ = parse_frame(synth())
    first = out.drop_duplicates("template_id")["template_id"].tolist()
    assert first == sorted(first)


def _feats():
    out, _ = parse_frame(synth())
    return out, structural.build_features(out)


def test_training_only_template_frequency():
    out, feats = _feats()
    new_id = out.loc[out["content"].str.contains("brand new"), "template_id"].iloc[0]
    assert (feats.loc[feats["template_id"] == new_id, "train_template_count"] == 0).all()
    tr = feats[feats["split"] == "train"]
    for tid, c in tr["template_id"].value_counts().items():
        assert (feats.loc[feats["template_id"] == tid, "train_template_count"] == c).all()
    assert abs(tr.drop_duplicates("template_id")["train_template_freq"].sum() - 1) < 1e-9


def test_changing_val_rows_does_not_change_train_features():
    out, feats = _feats()
    out2 = out.copy()
    out2.loc[out2["split"] != "train", "template_id"] = 999
    f2 = structural.build_features(out2)
    cols = ["train_template_count", "train_template_freq", "unseen_template"]
    mask = feats["split"] == "train"
    pd.testing.assert_frame_equal(feats.loc[mask, cols], f2.loc[mask, cols])


def test_unseen_indicator_and_scoring_handles_unseen_and_unknown_categories():
    out, feats = _feats()
    assert not feats.loc[feats["split"] == "train", "unseen_template"].any()
    assert feats.loc[feats["split"] == "validation", "unseen_template"].any()
    models = structural.fit_models(feats)
    s = structural.score(models, feats)
    assert len(s) == len(feats) and np.isfinite(s[["iforest_score_samples", "lof_score_samples"]].to_numpy()).all()
    assert (s["row_id"] == feats["row_id"]).all()


def test_encoder_and_scaler_fit_on_train_only():
    out, feats = _feats()
    models = structural.fit_models(feats)
    pre = models["preprocessor"]
    cats = pre.named_transformers_["cat"].categories_
    train = feats[feats["split"] == "train"]
    assert [list(c) for c in cats] == [sorted(train[c].unique()) for c in structural.CAT]
    assert "ZZZ" not in cats[1]
    sc = pre.named_transformers_["num"]
    np.testing.assert_allclose(sc.mean_, train[structural.NUM].mean().to_numpy())
    assert models["meta"]["n_fit_rows"] == len(train)
    assert set(models["meta"]["train_template_ids"]) == set(train["template_id"])


def test_unknown_category_encodes_to_zeros():
    out, feats = _feats()
    pre = structural.fit_models(feats)["preprocessor"]
    val = feats[feats["component"] == "ZZZ"]
    X = structural._matrix(pre, val)
    n_level = len(pre.named_transformers_["cat"].categories_[0])
    n_comp = len(pre.named_transformers_["cat"].categories_[1])
    start = len(structural.NUM) + len(structural.BIN) + n_level
    assert (X[:, start:start + n_comp] == 0).all()


def test_no_label_in_inputs_or_code(tmp_path):
    assert not any("label" in c for c in data.INPUT_COLS)
    p = tmp_path / "c.parquet"
    df = pd.DataFrame({c: ["x"] for c in data.INPUT_COLS})
    df["label_raw"] = "KERNDTLB"
    df.to_parquet(p, index=False)
    assert "label_raw" not in data.load_cleaned(p).columns
    for f in ["drain", "structural", "data", "parse_run", "structural_run"]:
        src = (ROOT / "bgl_prep" / f"{f}.py").read_text()
        assert not re.search(r"label_raw|is_anomaly", src), f

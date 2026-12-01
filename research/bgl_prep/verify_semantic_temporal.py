"""Fresh-process disk verification of Section 3. Run: python -m bgl_prep.verify_semantic_temporal [--deep]"""
import hashlib
import sys

import joblib
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from . import semantic, temporal
from .data import SPLITS, load_bounds
from .pipeline import PROCESSED, TABLES

PARQUETS = ["bgl_semantic_raw_scores", "bgl_temporal_features", "bgl_temporal_raw_scores"]
TABLE_FILES = ["bgl_semantic_summary", "bgl_temporal_feature_summary", "bgl_temporal_model_summary",
               "bgl_temporal_baseline_summary", "bgl_temporal_oov_summary"]


def main(deep: bool) -> int:
    errs: list[str] = []

    def check(ok, msg):
        print(("PASS " if ok else "FAIL ") + msg)
        if not ok:
            errs.append(msg)

    cleaned = pd.read_parquet(PROCESSED / "bgl_cleaned.parquet", columns=["row_id", "content"])
    parsed = pd.read_parquet(PROCESSED / "bgl_parsed.parquet", columns=["row_id", "timestamp", "template_id", "split"])
    sfe = pd.read_parquet(PROCESSED / "bgl_structural_features.parquet", columns=["row_id", "unseen_template"])
    bounds = load_bounds()
    n, train_end = len(cleaned), bounds["train"][1]
    exp_split = np.empty(n, dtype=object)
    for k in SPLITS:
        exp_split[bounds[k][0]:bounds[k][1]] = k

    sem = pd.read_parquet(PROCESSED / "bgl_semantic_raw_scores.parquet")
    tf = pd.read_parquet(PROCESSED / "bgl_temporal_features.parquet")
    ts_ = pd.read_parquet(PROCESSED / "bgl_temporal_raw_scores.parquet")
    emb = np.load(PROCESSED / "bgl_semantic_embeddings.npy", mmap_mode="r")
    # trusted: artifacts produced locally by semantic_run / temporal_run, never from outside
    proto = joblib.load(PROCESSED / "bgl_semantic_model.joblib")
    tmodels = joblib.load(PROCESSED / "bgl_temporal_models.joblib")

    for f in PARQUETS:
        names = pq.read_schema(PROCESSED / f"{f}.parquet").names
        check(not any("label" in c or "anomal" in c for c in names), f"{f}: no label/anomaly columns")
    for name, df in (("semantic scores", sem), ("temporal features", tf), ("temporal scores", ts_)):
        check(len(df) == n, f"{name}: row count == Section 1 ({n})")
        check(df["row_id"].equals(cleaned["row_id"]), f"{name}: row order == Section 1")
        check((df["split"].astype(str).to_numpy() == exp_split).all(), f"{name}: split alignment == split_indices.json")
    check(np.isfinite(sem[["semantic_dist", "semantic_cos"]].to_numpy()).all(), "semantic scores finite")
    check((sem["semantic_dist"] >= 0).all() and sem["semantic_cos"].between(-1 - 1e-5, 1 + 1e-5).all(), "semantic score ranges valid")
    check(np.isfinite(ts_[["freq_baseline_score", "bigram_surprise", "hmm_surprise"]].to_numpy()).all(), "temporal scores finite")
    check(np.isfinite(tf.drop(columns=["split", "is_oov"]).to_numpy(dtype="float64")).all(), "temporal features finite")

    # semantic
    uniq, codes = semantic.unique_messages(cleaned["content"].tolist())
    check(emb.shape == (len(uniq), 384) and emb.dtype == np.float32, f"embeddings shape/dtype {emb.shape}")
    check((sem["embedding_index"].to_numpy() == codes).all(), "embedding_index == exact-message factorization")
    samp = np.random.default_rng(1).choice(len(uniq), 5000, replace=False)
    e = np.asarray(emb[np.sort(samp)])
    check(np.isfinite(e).all() and abs(np.linalg.norm(e, axis=1) - 1).max() < 1e-3, "embeddings finite, unit-norm (sample)")
    m = proto["meta"]
    tr_idx = np.unique(codes[:train_end])
    check(m["fit_split"] == "train" and m["n_fit_rows"] == train_end and m["n_fit_unique"] == len(tr_idx),
          "prototype fit rows/unique == train split")
    check(m["fit_unique_idx_sha256"] == hashlib.sha256(tr_idx.astype("int64").tobytes()).hexdigest(),
          "prototype fit set == unique train messages (sha256)")
    check(proto["kmeans"].cluster_centers_.shape == (m["k"], 384), "prototype centroid shape")
    rescored = semantic.score_embeddings(proto, np.asarray(emb))
    for c in ("semantic_dist", "semantic_cos"):
        check(np.allclose(rescored[c].to_numpy()[codes], sem[c].to_numpy(), atol=1e-6), f"{c}: frozen prototypes reproduce saved scores")

    # temporal
    check(tf["row_id"].equals(parsed["row_id"]) and tf["template_id"].equals(parsed["template_id"]), "temporal rows match parsed")
    check((tf["is_oov"].to_numpy() == sfe["unseen_template"].to_numpy()).all(), "OOV flag == Section 2 unseen_template")
    ts = parsed["timestamp"].to_numpy("datetime64[ns]").astype("int64")
    check(np.all(np.diff(ts) >= 0), "timestamps non-decreasing")
    full = temporal.causal_features(ts)
    cols = list(full.columns)
    check(np.allclose(full.to_numpy(), tf[cols].to_numpy(), equal_nan=False), "features recomputed from timestamps == saved")
    k = 500_000
    check(np.allclose(temporal.causal_features(ts[:k]).to_numpy(), tf[cols].iloc[:k].to_numpy()), "features on first 500k rows alone == saved (past-only)")
    tid = parsed["template_id"].to_numpy()
    vocab = np.unique(tid[:train_end])
    mm = tmodels["meta"]
    check(np.array_equal(vocab, tmodels["vocab"]) and tmodels["n_symbols"] == len(vocab) + 1, "vocab == unique train templates (+OOV)")
    check(mm["fit_split"] == "train" and mm["n_fit_rows"] == train_end and
          mm["train_row_id_sha256"] == hashlib.sha256(cleaned["row_id"].to_numpy()[:train_end].astype("int64").tobytes()).hexdigest(),
          "temporal models fit rows == train split (sha256)")
    sym = temporal.to_symbols(tid, vocab)
    ref = pd.crosstab(pd.Series(sym[:train_end - 1]), pd.Series(sym[1:train_end])).reindex(
        index=range(len(vocab) + 1), columns=range(len(vocab) + 1), fill_value=0).to_numpy()
    check(np.array_equal(ref, tmodels["bigram"]["counts"]), "bigram counts == independent train-only crosstab")
    check(tmodels["bigram"]["counts"][:, -1].sum() == 0 and tmodels["bigram"]["counts"][-1].sum() == 0, "OOV symbol unobserved in train bigram")
    h = tmodels["hmm"]
    check(np.allclose(h["transmat"].sum(1), 1) and np.allclose(h["emission"].sum(1), 1) and np.isclose(h["startprob"].sum(), 1), "HMM params stochastic")
    check(np.allclose(h["emission"][:, -1] / h["emission"].sum(1), mm["oov_floor"], rtol=1e-3), "HMM OOV emission == fixed floor")
    f2, s2 = temporal.score_temporal(tmodels, tid, ts)
    for c in s2.columns:
        check(np.allclose(s2[c].to_numpy(), ts_[c].to_numpy(), atol=1e-9), f"{c}: frozen models reproduce saved scores")
    check(all((TABLES / f"{t}.csv").exists() for t in TABLE_FILES), "all 5 tables present")
    check(not list(TABLES.glob("*.md")), "no markdown result files")

    if deep:
        tm = np.zeros(n, dtype=bool)
        tm[:train_end] = True
        p2 = semantic.fit_prototypes(np.asarray(emb), codes, tm)
        from scipy.spatial.distance import cdist  # threaded float sums make identical refits differ ~1e-4
        gap = cdist(p2["kmeans"].cluster_centers_, proto["kmeans"].cluster_centers_).min(axis=1).max()
        rel = abs(p2["kmeans"].inertia_ - proto["kmeans"].inertia_) / proto["kmeans"].inertia_
        check(gap < 5e-3 and rel < 1e-4, f"K-Means refit on train matches saved centroids (gap {gap:.1e}, inertia rel {rel:.1e})")
        import os
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        from .semantic_run import make_encoder
        _, enc = make_encoder()
        pick = np.sort(np.random.default_rng(2).choice(len(uniq), 300, replace=False))
        fresh = enc([uniq[i] for i in pick])
        cos = (fresh * np.asarray(emb[pick])).sum(1)
        check(cos.min() > 0.999, f"re-embedding 300 random messages matches cache (min cos {cos.min():.6f})")
        m2 = temporal.fit_temporal(tid, cleaned["row_id"].to_numpy(), train_end)
        check(np.array_equal(m2["bigram"]["counts"], tmodels["bigram"]["counts"]), "bigram refit identical")
        check(all(np.allclose(m2["hmm"][q], tmodels["hmm"][q], atol=1e-8) for q in ("startprob", "transmat", "emission")), "HMM refit reproduces parameters")
        ones = pd.Series(1.0, index=pd.DatetimeIndex(parsed["timestamp"]))
        dup = parsed["timestamp"].duplicated(keep=False).to_numpy()
        ok = ~np.concatenate([[True], dup[:-1]])  # skip rows whose anchor row shares a timestamp
        for w in temporal.WINDOWS_S:  # pandas window ending at row i-1's time == strict count at row i
            pdf = ones.rolling(f"{w}s", closed="both").sum().to_numpy()
            exp = np.concatenate([[0.0], pdf[:-1]])
            check((exp[ok] == tf[f"rolling_count_{w}s"].to_numpy()[ok]).all(), f"pandas rolling({w}s) at row i-1 == strict count at row i")
    print("RESULT:", "FAILED" if errs else "ALL PASSED")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main("--deep" in sys.argv))

"""Stage D: causal temporal features, frozen train-only HMM / bigram / frequency scores."""
import time

import joblib
import numpy as np
import pandas as pd

from .data import SPLITS, load_bounds, split_column
from .pipeline import PROCESSED, TABLES
from .temporal import fit_temporal, score_temporal

SCORE_COLS = ["freq_baseline_score", "bigram_surprise", "hmm_surprise"]
FEAT_COLS = ["inter_arrival_s", "rolling_count_60s", "rolling_count_600s", "rolling_freq_60s",
             "rolling_freq_600s", "burst_rate"]


def stats(x: pd.Series) -> dict:
    return {"min": x.min(), "mean": x.mean(), "median": x.median(), "p99": x.quantile(.99),
            "max": x.max(), "std": x.std(), "n_nonfinite": int((~np.isfinite(x)).sum())}


def feature_summary(feats: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for s in SPLITS:
        sub = feats[feats["split"] == s]
        for c in FEAT_COLS:
            rows += [{"split": s, "feature": c, "stat": k, "value": float(v)} for k, v in stats(sub[c]).items()]
    return pd.DataFrame(rows)


def score_table(scores: pd.DataFrame, cols: list[str], extra: dict) -> pd.DataFrame:
    rows = []
    for name in cols:
        for s in SPLITS:
            rows.append({"score": name, "split": s, **extra.get(name, {}), **stats(scores.loc[scores["split"] == s, name])})
    return pd.DataFrame(rows)


def oov_summary(feats: pd.DataFrame, scores: pd.DataFrame, sym_prev_oov: pd.Series) -> pd.DataFrame:
    rows = []
    for s in SPLITS:
        m = (feats["split"] == s).to_numpy()
        oov = feats.loc[m, "is_oov"].to_numpy()
        rows.append({"split": s, "rows": int(m.sum()), "oov_rows": int(oov.sum()), "oov_rate": float(oov.mean()),
                     "oov_templates": int(feats.loc[m & feats["is_oov"].to_numpy(), "template_id"].nunique()),
                     "prev_oov_rows": int(sym_prev_oov[m].sum()),
                     "bigram_surprise_mean_oov": float(scores.loc[m, "bigram_surprise"][oov].mean()) if oov.any() else np.nan,
                     "bigram_surprise_mean_known": float(scores.loc[m, "bigram_surprise"][~oov].mean()),
                     "hmm_surprise_mean_oov": float(scores.loc[m, "hmm_surprise"][oov].mean()) if oov.any() else np.nan,
                     "hmm_surprise_mean_known": float(scores.loc[m, "hmm_surprise"][~oov].mean())})
    return pd.DataFrame(rows)


def run() -> dict:
    parsed = pd.read_parquet(PROCESSED / "bgl_parsed.parquet", columns=["row_id", "timestamp", "template_id"])
    sfe = pd.read_parquet(PROCESSED / "bgl_structural_features.parquet", columns=["row_id", "unseen_template"])
    assert (sfe["row_id"].to_numpy() == parsed["row_id"].to_numpy()).all()
    bounds = load_bounds()
    n, train_end = len(parsed), bounds["train"][1]
    tid, rid = parsed["template_id"].to_numpy(), parsed["row_id"].to_numpy()
    ts = parsed["timestamp"].to_numpy("datetime64[ns]").astype("int64")
    t0 = time.time()
    models = fit_temporal(tid, rid, train_end)
    fit_s = time.time() - t0
    t1 = time.time()
    feats, scores = score_temporal(models, tid, ts)
    score_s = time.time() - t1
    assert (feats["is_oov"].to_numpy() == sfe["unseen_template"].to_numpy()).all(), "OOV != Section 2 unseen"
    split = split_column(n, bounds)
    for df in (feats, scores):
        df.insert(0, "split", split)
        df.insert(0, "row_id", rid)
    feats.insert(2, "template_id", tid)
    prev_oov = pd.Series(np.concatenate([[False], feats["is_oov"].to_numpy()[:-1]]))
    feats.to_parquet(PROCESSED / "bgl_temporal_features.parquet", index=False)
    scores.to_parquet(PROCESSED / "bgl_temporal_raw_scores.parquet", index=False)
    joblib.dump(models, PROCESSED / "bgl_temporal_models.joblib", compress=3)
    feature_summary(feats).to_csv(TABLES / "bgl_temporal_feature_summary.csv", index=False)
    mm, h = models["meta"], models["hmm"]
    info = {"hmm_surprise": {"model": "CategoricalHMM", "params": f"states={mm['hmm_states']} iter_run={h['n_iter_run']} oov_floor={mm['oov_floor']}",
                             "fit_rows": mm["n_fit_rows"], "train_loglik_per_row": h["train_loglik"] / mm["n_fit_rows"]},
            "bigram_surprise": {"model": "BigramMarkov", "params": f"laplace_alpha={mm['bigram_alpha']} vocab={models['n_symbols']}(incl OOV)",
                                "fit_rows": mm["n_fit_rows"], "train_loglik_per_row": np.nan}}
    tbl = score_table(scores, ["hmm_surprise", "bigram_surprise"], info)
    tbl["fit_seconds"] = round(fit_s, 1); tbl["score_seconds"] = round(score_s, 1)
    tbl["score_direction"] = "higher=more anomalous (raw surprise, -log p)"
    tbl.to_csv(TABLES / "bgl_temporal_model_summary.csv", index=False)
    base = score_table(scores, ["freq_baseline_score", "bigram_surprise"],
                       {"freq_baseline_score": {"model": "FrequencyOnly", "params": "log1p(rolling_count_60s), unfitted", "fit_rows": 0},
                        "bigram_surprise": {"model": "BigramMarkov", "params": "laplace_alpha=1", "fit_rows": mm["n_fit_rows"]}})
    base["score_direction"] = "higher=more anomalous (raw)"
    base.to_csv(TABLES / "bgl_temporal_baseline_summary.csv", index=False)
    oov_summary(feats, scores, prev_oov).to_csv(TABLES / "bgl_temporal_oov_summary.csv", index=False)
    return models


if __name__ == "__main__":
    run()

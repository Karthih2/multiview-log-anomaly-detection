"""Per-view scores, unsupervised reliability, fusion variants. All fitted state is train-only."""
import numpy as np
import pandas as pd

from . import calibrate
from .threshold import causal_threshold

VIEWS = ("structural", "semantic", "temporal")
RELIABILITY_FLOOR = 0.05   # fixed; keeps every weight positive
STABILITY_WINDOW = 100
METHODS = ("structural", "semantic", "temporal", "equal", "rank", "reliability")
RAW_COLS = ["structural_if", "structural_lof", "semantic_dist", "temporal_freq", "temporal_bigram", "temporal_hmm"]


def view_scores(cal: dict[str, np.ndarray]) -> pd.DataFrame:
    return pd.DataFrame({
        "structural": (cal["structural_if"] + cal["structural_lof"]) / 2,
        "semantic": cal["semantic_dist"],
        "temporal": (cal["temporal_freq"] + cal["temporal_bigram"] + cal["temporal_hmm"]) / 3})


def timing_instability(inter_arrival_s: np.ndarray) -> np.ndarray:
    """Rolling std of log1p(inter-arrival) over the previous STABILITY_WINDOW rows (row i excluded)."""
    s = pd.Series(np.log1p(np.asarray(inter_arrival_s, dtype="float64"))).shift(1)
    return s.rolling(STABILITY_WINDOW, min_periods=1).std().fillna(0.0).to_numpy()


def fit_reliability(counts: np.ndarray, nearest: np.ndarray, inter_arrival_s: np.ndarray, train_end: int) -> dict:
    n_proto = int(nearest[:train_end].max()) + 1
    share = np.bincount(nearest[:train_end], minlength=n_proto) / train_end
    return {"struct_support": calibrate.fit_ecdf(counts[:train_end]),
            "proto_share": share,
            "proto_support": calibrate.fit_ecdf(share[nearest[:train_end]]),
            "instability": calibrate.fit_ecdf(timing_instability(inter_arrival_s)[:train_end])}


def apply_reliability(m: dict, counts, nearest, inter_arrival_s) -> pd.DataFrame:
    share = m["proto_share"][np.minimum(nearest, len(m["proto_share"]) - 1)]
    raw = {"structural": calibrate.apply_ecdf(m["struct_support"], counts),
           "semantic": calibrate.apply_ecdf(m["proto_support"], share),
           "temporal": 1.0 - calibrate.apply_ecdf(m["instability"], timing_instability(inter_arrival_s))}
    return pd.DataFrame({v: RELIABILITY_FLOOR + (1 - RELIABILITY_FLOOR) * raw[v] for v in VIEWS})


def weights_from_reliability(rel: pd.DataFrame) -> pd.DataFrame:
    return rel.div(rel.sum(axis=1), axis=0)


def fit_rank(views: pd.DataFrame, train_end: int) -> dict:
    """Two-stage percentile fusion: per-view ECDF of the combined view score, then ECDF of the mean."""
    stage1 = {v: calibrate.fit_ecdf(views[v].to_numpy()[:train_end]) for v in VIEWS}
    mean = np.mean([calibrate.apply_ecdf(stage1[v], views[v].to_numpy()) for v in VIEWS], axis=0)
    return {"stage1": stage1, "stage2": calibrate.fit_ecdf(mean[:train_end])}


def apply_rank(m: dict, views: pd.DataFrame) -> np.ndarray:
    mean = np.mean([calibrate.apply_ecdf(m["stage1"][v], views[v].to_numpy()) for v in VIEWS], axis=0)
    return calibrate.apply_ecdf(m["stage2"], mean)


def fuse(views: pd.DataFrame, weights: pd.DataFrame, rank_model: dict) -> pd.DataFrame:
    v = views[list(VIEWS)].to_numpy()
    return pd.DataFrame({
        "structural": views["structural"].to_numpy(), "semantic": views["semantic"].to_numpy(),
        "temporal": views["temporal"].to_numpy(), "equal": v.mean(axis=1),
        "rank": apply_rank(rank_model, views),
        "reliability": (v * weights[list(VIEWS)].to_numpy()).sum(axis=1)})


def compute_all(inp: pd.DataFrame, train_end: int) -> dict:
    """inp: row-ordered frame with RAW_COLS, nearest_prototype, train_template_count, inter_arrival_s.
    Everything fitted on rows [:train_end]; returns row-aligned outputs + fitted artifacts."""
    raw = {c: inp[c].to_numpy() for c in RAW_COLS}
    cal_models = calibrate.fit_scores(raw, train_end)
    cal = calibrate.apply_scores(cal_models, raw)
    views = view_scores(cal)
    rel_model = fit_reliability(inp["train_template_count"].to_numpy(), inp["nearest_prototype"].to_numpy(),
                                inp["inter_arrival_s"].to_numpy(), train_end)
    rel = apply_reliability(rel_model, inp["train_template_count"].to_numpy(),
                            inp["nearest_prototype"].to_numpy(), inp["inter_arrival_s"].to_numpy())
    weights = weights_from_reliability(rel)
    rank_model = fit_rank(views, train_end)
    fused = fuse(views, weights, rank_model)
    thr = {}
    for m in METHODS:
        t, f = causal_threshold(fused[m].to_numpy())
        thr[f"{m}_threshold"], thr[f"{m}_flag"] = t, f
    cal_df = pd.DataFrame(cal).join(views.add_prefix("view_"))
    return {"calibrated": cal_df, "fusion": fused, "weights": weights.add_prefix("w_").join(rel.add_prefix("r_")),
            "thresholds": pd.DataFrame(thr),
            "artifacts": {"calibration": cal_models, "reliability": rel_model, "rank": rank_model,
                          "params": {"reliability_floor": RELIABILITY_FLOOR, "stability_window": STABILITY_WINDOW,
                                     "fit_split": "train", "n_fit_rows": int(train_end)}}}

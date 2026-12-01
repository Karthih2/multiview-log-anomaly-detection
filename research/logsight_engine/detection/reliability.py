import numpy as np
import pandas as pd

# View quality is no longer a set of constants tuned on labelled test AUC. The multipliers here are
# neutral (1.0); real quality is measured from the unlabelled learning window by
# `view_quality_from_scores` and passed to `apply_quality_multiplier`. The dict keeps the view names and order.
VIEW_QUALITY_MULTIPLIER = {
    "semantic": 1.0,
    "structural": 1.0,
    "temporal": 1.0,
}

# A view is never muted completely: the weakest view keeps at least this share of quality.
MIN_VIEW_QUALITY = 0.1


def view_quality_from_scores(train_scores: np.ndarray) -> np.ndarray:
    """
    Unlabelled view quality from the learning window. A view whose scores barely move on normal data
    cannot separate anything, so its quality is its robust spread (99th minus 50th percentile of its own
    scores), scaled so the most informative view is 1. No labels are read.
    train_scores: shape (n_train, 3) in the order semantic, structural, temporal.
    """
    spread = np.percentile(train_scores, 99, axis=0) - np.percentile(train_scores, 50, axis=0)
    top = spread.max()
    if not np.isfinite(top) or top <= 0:
        return np.ones(train_scores.shape[1])
    return np.clip(spread / top, MIN_VIEW_QUALITY, 1.0)


def semantic_reliability(embeddings: np.ndarray, kmeans_centers: np.ndarray, k: int = 10,
                         chunk: int = 200_000) -> np.ndarray:
    """
    Neighbor density: how many training prototypes are 'nearby' this point's
    region of embedding space. Denser neighborhoods = more training exposure
    to this kind of pattern = more reliable semantic judgment.
    Approximated here via distance to the k nearest prototype centers —
    tighter/closer spread = higher reliability.
    """
    from sklearn.metrics.pairwise import cosine_similarity
    reliability = np.concatenate([  # chunked: same values, bounded memory
        np.sort(cosine_similarity(embeddings[i:i + chunk], kmeans_centers), axis=1)[:, -k:].mean(axis=1)
        for i in range(0, len(embeddings), chunk)])  # k closest prototypes; closer/denser = higher
    return np.clip(reliability, 0, 1)


def structural_reliability(struct: pd.DataFrame, fit_rows: int = None) -> np.ndarray:
    """
    Template support count: how many times has this template_id been seen?
    More support = more reliable structural judgment about it.
    Log-scaled and normalized to [0,1] since raw counts span orders of magnitude
    (some templates seen once, others 100k+ times).

    NOTE: this reads struct["template_global_freq"], which MUST be computed
    from TRAINING data only (see fix in src/features/structural.py) — if it
    was computed over the full dataset including test rows, this is leaking
    test-set information into a value used at both train and inference time.
    """
    freq = struct["template_global_freq"].values.astype(float)
    log_freq = np.log1p(freq)
    ref = log_freq[:fit_rows]  # range from the learning window when fit_rows is given
    reliability = (log_freq - ref.min()) / (ref.max() - ref.min() + 1e-9)
    return reliability


def temporal_reliability(temp: pd.DataFrame, window: int = 100, fit_rows: int = None) -> np.ndarray:
    """
    Historical frequency variance: how stable/predictable has event frequency
    been recently? Low variance = the temporal model has a clear, stable
    pattern to judge against = more reliable. High variance = volatile,
    unpredictable period = temporal judgments are shakier.
    """
    freq = temp["rolling_freq"].fillna(0)
    rolling_var = freq.rolling(window, min_periods=1).var().fillna(0)
    inv_var = 1 / (1 + rolling_var)
    ref = inv_var.iloc[:fit_rows]  # range from the learning window when fit_rows is given
    reliability = (inv_var - ref.min()) / (ref.max() - ref.min() + 1e-9)
    return reliability.values


def softmax_weights(reliabilities: np.ndarray) -> np.ndarray:
    """
    reliabilities: shape (n_rows, 3) — one column per view.
    Returns weights of the same shape, each row summing to 1.
    """
    exp = np.exp(reliabilities - reliabilities.max(axis=1, keepdims=True))
    weights = exp / exp.sum(axis=1, keepdims=True)
    return weights


def apply_quality_multiplier(weights: np.ndarray, quality: np.ndarray | None = None) -> np.ndarray:
    """
    Multiplies the dynamic softmax weights by each view's quality, then re-normalizes each row back to
    summing to 1, so a view that looks confident but carries little signal cannot dominate fusion.
    `quality` comes from `view_quality_from_scores`; without it the neutral constants apply.
    """
    multipliers = quality if quality is not None else np.array([
        VIEW_QUALITY_MULTIPLIER["semantic"],
        VIEW_QUALITY_MULTIPLIER["structural"],
        VIEW_QUALITY_MULTIPLIER["temporal"],
    ])
    adjusted = weights * multipliers
    adjusted = adjusted / adjusted.sum(axis=1, keepdims=True)
    return adjusted


def fuse_scores(scores: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """
    scores, weights: both shape (n_rows, 3).
    Final score = weighted sum per row.
    """
    return (scores * weights).sum(axis=1)

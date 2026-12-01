"""Training-only empirical-CDF (mid-rank percentile) calibration. Output: higher = more anomalous."""
import numpy as np

# name -> (source column, higher_is_anomalous)
SCORE_SPECS = {
    "structural_if": ("iforest_score_samples", False),
    "structural_lof": ("lof_score_samples", False),
    "semantic_dist": ("semantic_dist", True),
    "temporal_freq": ("freq_baseline_score", True),
    "temporal_bigram": ("bigram_surprise", True),
    "temporal_hmm": ("hmm_surprise", True),
}


def orient(x: np.ndarray, higher_is_anomalous: bool) -> np.ndarray:
    x = np.asarray(x, dtype="float64")
    return x if higher_is_anomalous else -x


def fit_ecdf(train_values: np.ndarray) -> dict:
    """Compact ECDF: sorted unique train values + cumulative counts."""
    u, c = np.unique(np.asarray(train_values, dtype="float64"), return_counts=True)
    cs = np.cumsum(c)
    return {"values": u, "cum": np.concatenate([[0], cs]), "n_train": int(cs[-1]),
            "min": float(u[0]), "median": float(u[np.searchsorted(cs, cs[-1] / 2)]),
            "max": float(u[-1]), "n_unique": int(len(u))}


def apply_ecdf(model: dict, x: np.ndarray) -> np.ndarray:
    """Mid-rank percentile in [0,1] against frozen train values; beyond-range values saturate at 0/1."""
    x = np.asarray(x, dtype="float64")
    lo = model["cum"][np.searchsorted(model["values"], x, side="left")]
    hi = model["cum"][np.searchsorted(model["values"], x, side="right")]
    return (lo + hi) / (2.0 * model["n_train"])


def fit_scores(raw: dict[str, np.ndarray], train_end: int) -> dict:
    """raw: name -> full-length raw array in row order. Fits on rows [:train_end] only."""
    out = {}
    for name, (col, hia) in SCORE_SPECS.items():
        m = fit_ecdf(orient(raw[name][:train_end], hia))
        m.update({"source_column": col, "higher_is_anomalous_raw": hia, "flipped": not hia,
                  "method": "train empirical CDF, mid-rank percentile"})
        out[name] = m
    return out


def apply_scores(models: dict, raw: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    return {n: apply_ecdf(models[n], orient(raw[n], models[n]["higher_is_anomalous_raw"])) for n in SCORE_SPECS}

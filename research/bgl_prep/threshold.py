"""Causal rolling median + MAD threshold. Threshold at row i uses rows < i only."""
import numpy as np
import pandas as pd

WINDOW, K, MIN_PERIODS, MIN_SCALE = 5000, 3.0, 200, 0.01  # Section 4 defaults, never tuned there


def rolling_med_mad(x: np.ndarray, window: int = WINDOW, min_periods: int = MIN_PERIODS):
    """Streaming median and MAD over the previous `window` rows (row i excluded).
    Each deviation |x_j - median_j| itself used only rows < j.
    # ponytail: approximates the exact windowed MAD; exact rolling MAD is O(n*window)."""
    s = pd.Series(np.asarray(x, dtype="float64"))
    med = s.shift(1).rolling(window, min_periods=min_periods).median()
    dev = (s - med).abs()
    mad = dev.shift(1).rolling(window, min_periods=min_periods).median()
    return med.to_numpy(), mad.to_numpy()


def threshold_from_stats(med: np.ndarray, mad: np.ndarray, k: float = K, min_scale: float = MIN_SCALE) -> np.ndarray:
    return med + k * np.maximum(1.4826 * mad, min_scale)


def flags(x: np.ndarray, thr: np.ndarray) -> np.ndarray:
    out = np.zeros(len(thr), dtype=bool)
    ok = ~np.isnan(thr)
    out[ok] = np.asarray(x, dtype="float64")[ok] > thr[ok]
    return out


def causal_threshold(x: np.ndarray, window: int = WINDOW, k: float = K,
                     min_periods: int = MIN_PERIODS, min_scale: float = MIN_SCALE):
    """Returns (threshold, flag). NaN threshold -> flag False."""
    med, mad = rolling_med_mad(x, window, min_periods)
    thr = threshold_from_stats(med, mad, k, min_scale)
    return thr, flags(x, thr)

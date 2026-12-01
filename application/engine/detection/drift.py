"""Drift monitoring: windowed KS test against the learning window, plus a shuffle control."""
import numpy as np
import pandas as pd
from scipy.stats import ks_2samp


def embedding_centroid_distance(embeddings: np.ndarray, reference_centroid: np.ndarray) -> np.ndarray:
    """Distance of every line's embedding from the learning-window centroid."""
    return np.linalg.norm(embeddings - reference_centroid, axis=1)


def windowed_ks_drift(reference_values: np.ndarray, full_values: np.ndarray,
                      window_size: int = 50_000, step: int = 50_000,
                      p_threshold: float = 0.01, consecutive_required: int = 3,
                      reference_sample_size: int = 50_000, random_seed: int = 42):
    """KS-test each window against a reference sample; drift needs p < threshold for N windows in a row.
    Returns the per-window table and the start row where drift was first flagged (or None)."""
    rng = np.random.default_rng(random_seed)
    reference = reference_values
    if len(reference) > reference_sample_size:
        reference = rng.choice(reference, size=reference_sample_size, replace=False)
    rows, streak, first_flagged = [], 0, None
    for start in range(0, len(full_values), step):
        window = full_values[start:start + window_size]
        if len(window) < 100:
            continue
        stat, p_value = ks_2samp(reference, window)
        streak = streak + 1 if p_value < p_threshold else 0
        flagged = streak >= consecutive_required
        first_flagged = start if flagged and first_flagged is None else first_flagged
        rows.append({"window_start": start, "window_end": start + len(window), "ks_stat": stat,
                     "p_value": p_value, "consecutive_low_p": streak, "drift_flagged": flagged})
    return pd.DataFrame(rows), first_flagged


def random_shuffle_control_test(reference_values: np.ndarray, random_seed: int = 42) -> dict:
    """KS-test two random halves of the learning window; a significant result means the test, not the data, is at fault."""
    shuffled = np.random.default_rng(random_seed).permutation(reference_values)
    a, b = shuffled[:len(shuffled) // 2], shuffled[len(shuffled) // 2:]
    stat, p_value = ks_2samp(a, b)
    return {"ks_stat": stat, "p_value": p_value, "group_a_mean": a.mean(), "group_a_std": a.std(),
            "group_b_mean": b.mean(), "group_b_std": b.std()}

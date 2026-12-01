import time
import numpy as np
import pandas as pd
from hmmlearn import hmm

RANDOM_SEED = 42

# Full run — set back to True if you ever need to re-test on a slice
TEST_MODE = False
TEST_ROWS = 50_000


def fit_hmm(train_template_ids: np.ndarray, n_states: int = 10):
    X = train_template_ids.reshape(-1, 1)
    lengths = [len(X)]

    model = hmm.CategoricalHMM(n_components=n_states, random_state=RANDOM_SEED, n_iter=50)
    model.fit(X, lengths)
    return model


def hmm_sequence_score(template_ids: np.ndarray, model: hmm.CategoricalHMM,
                        window: int = 20, stride: int = 10) -> np.ndarray:
    """
    Scores sequences using the HMM, but only every `stride`-th row instead
    of every single row (adjacent rows have almost entirely overlapping
    windows, so scoring every position is redundant). Un-scored rows are
    forward-filled from the nearest preceding scored point.

    A window the HMM cannot score (a template unseen in training raises, or
    the log-likelihood is -inf) is novel, so it gets the highest finite score
    seen so far; before any finite score exists it gets the 99th percentile of
    the computed scores. Scores stay finite, so min-max normalization is safe.
    """
    X = template_ids.reshape(-1, 1)
    n = len(X)
    scores = np.zeros(n)

    computed_idx = list(range(0, n, stride))
    if computed_idx[-1] != n - 1:
        computed_idx.append(n - 1)
    computed_set = set(computed_idx)

    max_seen = None
    novel = []
    for i in computed_idx:
        lo = max(0, i - window + 1)
        chunk = X[lo:i + 1]
        try:
            log_likelihood = model.score(chunk)
        except Exception:
            log_likelihood = -np.inf
        if np.isfinite(log_likelihood):
            scores[i] = -log_likelihood / len(chunk)
            max_seen = scores[i] if max_seen is None else max(max_seen, scores[i])
        elif max_seen is not None:
            scores[i] = max_seen
        else:
            novel.append(i)
    if novel:
        novel_set = set(novel)
        done = [i for i in computed_idx if i not in novel_set]
        fill = float(np.percentile(scores[done], 99)) if done else 0.0
        scores[novel] = fill

    last_val = scores[0]
    for i in range(n):
        if i in computed_set:
            last_val = scores[i]
        else:
            scores[i] = last_val

    return scores


def rolling_zscore(freq_series: pd.Series, window: int = 50) -> np.ndarray:
    roll_mean = freq_series.rolling(window, min_periods=1).mean()
    roll_std = freq_series.rolling(window, min_periods=1).std().fillna(1e-9) + 1e-9
    z = (freq_series - roll_mean) / roll_std
    return z.values

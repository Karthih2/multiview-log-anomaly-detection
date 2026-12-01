"""Temporal view: causal features, bigram Markov and HMM surprise, frequency baseline.
Baseline features at row i use rows strictly before i. Models are fit on train rows only."""
import hashlib

import numpy as np
import pandas as pd
from hmmlearn.hmm import CategoricalHMM

WINDOWS_S = (60, 600)
ALPHA = 1.0            # Laplace smoothing for the bigram model
OOV_FLOOR = 1e-6       # fixed HMM emission mass for the OOV symbol (not tuned)
HMM_STATES, HMM_ITER, HMM_CHUNK, SEED = 8, 30, 5000, 42


def causal_features(ts_ns: np.ndarray) -> pd.DataFrame:
    """ts_ns: sorted int64 ns timestamps. Baselines at row i use rows < i only and are anchored at the
    previous row's time, so row i (time or payload) never influences its own baseline.
    inter_arrival_s is the current event's own gap (an observation, excluded from every baseline)."""
    n = len(ts_ns)
    idx = np.arange(n)
    prev = np.concatenate([ts_ns[:1], ts_ns[:-1]])  # prev[i] = ts[i-1]; row 0 has no history
    out = {"inter_arrival_s": np.diff(ts_ns, prepend=ts_ns[:1]) / 1e9}
    for w in WINDOWS_S:
        left = np.searchsorted(ts_ns, prev - int(w * 1e9), side="left")
        cnt = np.where(idx == 0, 0, idx - left)  # rows left..i-1
        out[f"rolling_count_{w}s"] = cnt
        out[f"rolling_freq_{w}s"] = cnt / w
    f_short, f_long = out[f"rolling_freq_{WINDOWS_S[0]}s"], out[f"rolling_freq_{WINDOWS_S[1]}s"]
    out["burst_rate"] = np.divide(f_short, f_long, out=np.ones(n), where=f_long > 0)  # no history -> neutral 1
    return pd.DataFrame(out)


def vocab_from_train(template_ids: np.ndarray, train_end: int) -> np.ndarray:
    return np.unique(template_ids[:train_end])


def to_symbols(template_ids: np.ndarray, vocab: np.ndarray) -> np.ndarray:
    """Known template -> index in vocab; anything unseen in train -> explicit OOV symbol len(vocab)."""
    pos = np.searchsorted(vocab, template_ids)
    pos_c = np.minimum(pos, len(vocab) - 1)
    return np.where(vocab[pos_c] == template_ids, pos_c, len(vocab)).astype("int32")


def fit_bigram(sym: np.ndarray, train_end: int, n_symbols: int) -> dict:
    s = sym[:train_end]
    c = np.zeros((n_symbols, n_symbols), dtype="int64")
    np.add.at(c, (s[:-1], s[1:]), 1)
    return {"counts": c, "unigram": np.bincount(s, minlength=n_symbols).astype("int64"), "alpha": ALPHA}


def bigram_surprise(model: dict, sym: np.ndarray) -> np.ndarray:
    """-log P(cur | prev); first row uses the smoothed unigram. OOV transitions get smoothed floor mass."""
    c, u, a = model["counts"], model["unigram"], model["alpha"]
    v = c.shape[0]
    p = (c[sym[:-1], sym[1:]] + a) / (c.sum(axis=1)[sym[:-1]] + a * v)
    p0 = (u[sym[0]] + a) / (u.sum() + a * v)
    return -np.log(np.concatenate([[p0], p]))


def fit_hmm(sym: np.ndarray, train_end: int, n_symbols: int) -> dict:
    s = sym[:train_end].reshape(-1, 1)
    lengths = [HMM_CHUNK] * (len(s) // HMM_CHUNK) + ([len(s) % HMM_CHUNK] if len(s) % HMM_CHUNK else [])
    m = CategoricalHMM(n_components=HMM_STATES, n_features=n_symbols, n_iter=HMM_ITER, tol=1e-3,
                       random_state=SEED)
    m.fit(s, lengths)
    b = m.emissionprob_.copy()
    b[:, n_symbols - 1] = OOV_FLOOR  # OOV is the last symbol, never seen in training
    b = np.maximum(b, 1e-12)
    return {"startprob": m.startprob_.copy(), "transmat": m.transmat_.copy(),
            "emission": b / b.sum(axis=1, keepdims=True), "train_loglik": float(m.score(s, lengths)),
            "n_iter_run": int(m.monitor_.iter)}


def hmm_surprise(model: dict, sym: np.ndarray) -> np.ndarray:
    """Causal one-step predictive surprise -log P(o_t | o_<t) from the filtered state, frozen params."""
    a_mat, bt = model["transmat"], model["emission"].T
    alpha = model["startprob"]
    out = np.empty(len(sym))
    for t, o in enumerate(sym.tolist()):
        w = (alpha if t == 0 else alpha @ a_mat) * bt[o]
        p = w.sum()
        out[t] = -np.log(p)
        alpha = w / p
    return out


def fit_temporal(template_ids: np.ndarray, row_ids: np.ndarray, train_end: int) -> dict:
    vocab = vocab_from_train(template_ids, train_end)
    n_sym = len(vocab) + 1
    sym = to_symbols(template_ids, vocab)
    return {"vocab": vocab, "n_symbols": n_sym,
            "bigram": fit_bigram(sym, train_end, n_sym), "hmm": fit_hmm(sym, train_end, n_sym),
            "meta": {"fit_split": "train", "n_fit_rows": int(train_end),
                     "train_row_id_sha256": hashlib.sha256(row_ids[:train_end].astype("int64").tobytes()).hexdigest(),
                     "train_row_id_max": int(row_ids[:train_end].max()), "windows_s": WINDOWS_S,
                     "bigram_alpha": ALPHA, "oov_floor": OOV_FLOOR, "hmm_states": HMM_STATES,
                     "hmm_iter": HMM_ITER, "hmm_chunk": HMM_CHUNK, "seed": SEED}}


def score_temporal(models: dict, template_ids: np.ndarray, ts_ns: np.ndarray) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Returns (features, raw scores) using frozen train vocab/statistics."""
    sym = to_symbols(template_ids, models["vocab"])
    feats = causal_features(ts_ns)
    feats.insert(0, "is_oov", sym == models["n_symbols"] - 1)
    scores = pd.DataFrame({"freq_baseline_score": np.log1p(feats["rolling_count_60s"].to_numpy()),
                           "bigram_surprise": bigram_surprise(models["bigram"], sym),
                           "hmm_surprise": hmm_surprise(models["hmm"], sym)})
    return feats, scores

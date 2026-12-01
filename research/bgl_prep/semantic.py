"""Semantic view: cached per-message embeddings, train-only K-Means prototypes, raw scores.
Inputs are message text only."""
import hashlib
from collections.abc import Callable, Sequence

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans

MODEL_NAME = "all-MiniLM-L6-v2"
MAX_SEQ_LENGTH = 128
K = 32
SEED = 42


def unique_messages(contents: Sequence[str]) -> tuple[list[str], np.ndarray]:
    """Exact-match cache key: identical messages share one embedding."""
    codes, uniq = pd.factorize(pd.Series(contents, dtype=object))
    return list(uniq), codes.astype("int32")


def embed_unique(uniq: list[str], encode: Callable[[list[str]], np.ndarray], chunk: int = 20_000) -> np.ndarray:
    parts = [np.asarray(encode(uniq[i:i + chunk]), dtype="float32") for i in range(0, len(uniq), chunk)]
    return np.concatenate(parts)


def fit_prototypes(emb: np.ndarray, codes: np.ndarray, train_mask: np.ndarray,
                   k: int = K, seed: int = SEED) -> dict:
    """K-Means on the unique train messages, weighted by train row counts (== fitting on train rows)."""
    counts = np.bincount(codes[train_mask], minlength=len(emb))
    idx = np.flatnonzero(counts)
    km = KMeans(n_clusters=min(k, len(idx)), n_init=3, random_state=seed)
    km.fit(emb[idx], sample_weight=counts[idx])
    c = km.cluster_centers_
    return {"kmeans": km, "centroids_unit": c / np.linalg.norm(c, axis=1, keepdims=True),
            "meta": {"fit_split": "train", "n_fit_rows": int(counts.sum()), "n_fit_unique": int(len(idx)),
                     "fit_unique_idx_sha256": hashlib.sha256(idx.astype("int64").tobytes()).hexdigest(),
                     "k": int(km.n_clusters), "seed": seed, "model_name": MODEL_NAME,
                     "dim": int(emb.shape[1])}}


def score_embeddings(proto: dict, emb: np.ndarray, chunk: int = 100_000) -> pd.DataFrame:
    """Raw scores vs frozen prototypes: euclidean distance to nearest centroid, max cosine, nearest id."""
    km, cu = proto["kmeans"], proto["centroids_unit"]
    dist, cos, near = [], [], []
    for i in range(0, len(emb), chunk):
        e = emb[i:i + chunk]
        d = km.transform(e)
        dist.append(d.min(axis=1))
        near.append(d.argmin(axis=1))
        n = np.linalg.norm(e, axis=1, keepdims=True)
        cos.append(((e / np.maximum(n, 1e-12)) @ cu.T).max(axis=1))
    return pd.DataFrame({"semantic_dist": np.concatenate(dist), "semantic_cos": np.concatenate(cos),
                         "nearest_prototype": np.concatenate(near).astype("int16")})


def row_scores(unique_scores: pd.DataFrame, codes: np.ndarray, row_id: np.ndarray, split) -> pd.DataFrame:
    out = unique_scores.iloc[codes].reset_index(drop=True)
    out.insert(0, "embedding_index", codes)
    out.insert(0, "split", split)
    out.insert(0, "row_id", row_id)
    return out

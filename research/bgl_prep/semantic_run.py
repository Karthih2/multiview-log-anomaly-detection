"""Stage C: semantic embeddings (cached by exact message), train-only prototypes, raw scores."""
import os
import time

import joblib
import numpy as np
import pandas as pd
import psutil

from .data import SPLITS, load_bounds, load_cleaned, split_column
from .pipeline import PROCESSED, TABLES
from .semantic import (MAX_SEQ_LENGTH, MODEL_NAME, embed_unique, fit_prototypes, row_scores,
                       score_embeddings, unique_messages)


def peak_mb() -> float:
    mi = psutil.Process().memory_info()
    return round(getattr(mi, "peak_wset", mi.rss) / 2**20, 1)


def make_encoder(device: str = "cpu"):
    os.environ.setdefault("HF_HUB_OFFLINE", "1")  # use the local cache only; never download
    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer(MODEL_NAME, device=device)
    model.max_seq_length = MAX_SEQ_LENGTH
    return model, lambda msgs: model.encode(msgs, batch_size=256, normalize_embeddings=True,
                                            show_progress_bar=False, convert_to_numpy=True)


def load_or_embed(uniq: list[str], encode, path=None, n_check: int = 200):
    """Reuse the saved unique-message matrix when shape and a random re-embedding spot check agree."""
    path = path or PROCESSED / "bgl_semantic_embeddings.npy"
    if path.exists():
        emb = np.load(path)
        if emb.shape[0] == len(uniq):
            pick = np.sort(np.random.default_rng(0).choice(len(uniq), min(n_check, len(uniq)), replace=False))
            fresh = np.asarray(encode([uniq[i] for i in pick]), dtype="float32")
            if ((fresh * emb[pick]).sum(1) > 0.9999).all():
                return emb, "cache"
    return embed_unique(uniq, encode), "computed"


def summary(meta: dict, scores: pd.DataFrame, extra: dict) -> pd.DataFrame:
    rows = [(k, v) for k, v in {**extra, **{f"proto_{k}": v for k, v in meta.items()}}.items()]
    for s in SPLITS:
        sub = scores[scores["split"] == s]
        for c in ("semantic_dist", "semantic_cos"):
            for stat in ("min", "mean", "max", "std"):
                rows.append((f"{s}_{c}_{stat}", float(getattr(sub[c], stat)())))
    return pd.DataFrame(rows, columns=["metric", "value"])


def run(device: str = "cpu") -> None:
    cleaned = load_cleaned()
    bounds = load_bounds()
    split = split_column(len(cleaned), bounds)
    uniq, codes = unique_messages(cleaned["content"].tolist())
    model, encode = make_encoder(device)
    t0 = time.time()
    emb, source = load_or_embed(uniq, encode)
    embed_s = time.time() - t0
    train_mask = np.zeros(len(cleaned), dtype=bool)
    train_mask[bounds["train"][0]:bounds["train"][1]] = True
    t1 = time.time()
    proto = fit_prototypes(emb, codes, train_mask)
    fit_s = time.time() - t1
    scores = row_scores(score_embeddings(proto, emb), codes, cleaned["row_id"].to_numpy(), split)
    np.save(PROCESSED / "bgl_semantic_embeddings.npy", emb)
    scores.to_parquet(PROCESSED / "bgl_semantic_raw_scores.parquet", index=False)
    joblib.dump(proto, PROCESSED / "bgl_semantic_model.joblib", compress=3)
    extra = {"embedding_model": MODEL_NAME, "embedding_dim": emb.shape[1], "max_seq_length": MAX_SEQ_LENGTH,
             "device": device, "embedding_source": source, "total_rows": len(cleaned), "unique_messages": len(uniq),
             "cache_hit_rate": 1 - len(uniq) / len(cleaned), "train_rows": int(train_mask.sum()),
             "embedding_seconds": round(embed_s, 1), "kmeans_seconds": round(fit_s, 1),
             "peak_memory_mb": peak_mb(), "embedding_file": "unique-message matrix; row map = embedding_index",
             "score_direction": "dist: higher=more anomalous; cos: higher=more normal"}
    summary(proto["meta"], scores, extra).to_csv(TABLES / "bgl_semantic_summary.csv", index=False)


if __name__ == "__main__":
    run()

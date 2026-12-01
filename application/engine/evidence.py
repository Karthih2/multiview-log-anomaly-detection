"""Evidence package for one flagged line: per-view deviation, nearest normal line, preceding events."""
import numpy as np
import pandas as pd
from sklearn.metrics.pairwise import cosine_similarity

VIEWS = ("semantic", "structural", "temporal")


def nearest_normal_example(row_idx: int, embeddings: np.ndarray, is_anomaly: np.ndarray,
                           template_ids: np.ndarray, df: pd.DataFrame) -> list[dict]:
    """Most similar normal line, preferring one with the same template (global search if none)."""
    candidates = np.where((template_ids == template_ids[row_idx]) & ~is_anomaly)[0]
    if len(candidates) == 0:
        candidates = np.where(~is_anomaly)[0]
    sims = cosine_similarity(embeddings[row_idx].reshape(1, -1), embeddings[candidates])[0]
    best = int(candidates[sims.argmax()])
    return [{"row_index": best, "time": str(df.iloc[best]["time"]),
             "content": df.iloc[best]["content"], "similarity": float(sims.max())}]


def preceding_sequence(row_idx: int, df: pd.DataFrame, window: int = 5) -> list[dict]:
    """The events right before the flagged line, oldest first."""
    before = df.iloc[max(0, row_idx - window):row_idx]
    return [{"time": str(t), "content": c, "template_id": int(i)}
            for t, c, i in zip(before["time"], before["content"], before["template_id"])]


def build_evidence_package(row_idx: int, df: pd.DataFrame, embeddings: np.ndarray,
                           sem_scores: np.ndarray, struct_scores: np.ndarray, temp_scores: np.ndarray,
                           final_scores: np.ndarray, weights: np.ndarray, is_anomaly: np.ndarray,
                           severity_bucket: np.ndarray, template_ids: np.ndarray) -> dict:
    row, scores = df.iloc[row_idx], (sem_scores, struct_scores, temp_scores)
    per_view = {v: {"score": float(s[row_idx]), "weight": float(weights[row_idx][i])}
                for i, (v, s) in enumerate(zip(VIEWS, scores))}
    return {
        "row_index": int(row_idx), "time": str(row["time"]), "component": row["component"],
        "node": row["node"], "content": row["content"], "template": row["template"],
        "final_anomaly_score": float(final_scores[row_idx]), "severity": str(severity_bucket[row_idx]),
        "per_view_deviation": per_view,
        "dominant_contributing_view": max(per_view, key=lambda v: per_view[v]["score"] * per_view[v]["weight"]),
        "nearest_normal_example": nearest_normal_example(row_idx, embeddings, is_anomaly, template_ids, df),
        "preceding_events": preceding_sequence(row_idx, df),
    }

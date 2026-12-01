"""Evaluation inputs: Section 4 scores plus labels (the only place labels are joined in)."""
import numpy as np
import pandas as pd

from bgl_prep.data import load_bounds
from bgl_prep.pipeline import PROCESSED

from .bgl_label_distribution import read_raw_labels
from .bgl_selection import BASE_METHODS, VIEWS, seen_mask

SOURCES = ["bgl_cleaned.parquet", "bgl_structural_features.parquet", "bgl_calibrated_view_scores.parquet",
           "bgl_fusion_scores.parquet", "split_indices.json"]


def load_scores() -> tuple[pd.DataFrame, np.ndarray, np.ndarray]:
    """Returns (scores incl. view columns, row_id, template_id); all in stream order."""
    fus = pd.read_parquet(PROCESSED / "bgl_fusion_scores.parquet", columns=["row_id", "split", *BASE_METHODS])
    cal = pd.read_parquet(PROCESSED / "bgl_calibrated_view_scores.parquet", columns=["row_id", *[f"view_{v}" for v in VIEWS]])
    sf = pd.read_parquet(PROCESSED / "bgl_structural_features.parquet", columns=["row_id", "template_id", "train_template_count"])
    assert (fus["row_id"].to_numpy() == cal["row_id"].to_numpy()).all() and (fus["row_id"].to_numpy() == sf["row_id"].to_numpy()).all()
    scores = pd.concat([fus[list(BASE_METHODS)], cal.drop(columns="row_id")], axis=1)
    tid = sf["template_id"].to_numpy()
    assert (seen_mask(tid, load_bounds()["train"][1]) == (sf["train_template_count"].to_numpy() > 0)).all(), "seen != Section 2 membership"
    return scores, fus["row_id"].to_numpy(), tid


def load_labels(row_id: np.ndarray) -> np.ndarray:
    """Anomaly flag per stream row (raw first field != '-'), aligned by row_id."""
    return (read_raw_labels().iloc[row_id].to_numpy() != "-")

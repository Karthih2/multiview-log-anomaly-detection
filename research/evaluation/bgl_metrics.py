"""Binary detection metrics for BGL evaluation (labels are inputs here, never loaded here)."""
import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score


def counts(y: np.ndarray, pred: np.ndarray) -> dict:
    tp = int((y & pred).sum()); fp = int((~y & pred).sum())
    fn = int((y & ~pred).sum()); tn = int((~y & ~pred).sum())
    return {"true_positives": tp, "false_positives": fp, "false_negatives": fn, "true_negatives": tn}


def prf(c: dict) -> dict:
    p = c["true_positives"] / max(c["true_positives"] + c["false_positives"], 1)
    r = c["true_positives"] / max(c["true_positives"] + c["false_negatives"], 1)
    return {"precision": p, "recall": r, "f1": 2 * p * r / (p + r) if p + r else 0.0,
            "fpr": c["false_positives"] / max(c["false_positives"] + c["true_negatives"], 1)}


def binary_metrics(y: np.ndarray, score: np.ndarray, pred: np.ndarray) -> dict:
    """y, pred: bool arrays. PR/ROC-AUC use the raw score; NaN when only one class is present."""
    y, pred = np.asarray(y, dtype=bool), np.asarray(pred, dtype=bool)
    c = counts(y, pred)
    both = 0 < y.sum() < len(y)
    return {"rows": len(y), "true_anomalies": int(y.sum()), "flagged_rows": int(pred.sum()),
            "alerts_per_1000": 1000.0 * pred.sum() / max(len(y), 1),
            "pr_auc": float(average_precision_score(y, score)) if both else float("nan"),
            "roc_auc": float(roc_auc_score(y, score)) if both else float("nan"), **prf(c), **c}

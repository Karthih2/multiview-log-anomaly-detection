"""Validation-only selection (static fusion weights, threshold parameters) and locked evaluation.

Protocol: selection sees scores up to the end of validation and validation labels only.
Test labels enter only evaluate_locked(), after the configuration is frozen."""
import itertools
import time

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, precision_recall_curve

from bgl_prep.threshold import flags, rolling_med_mad, threshold_from_stats

from .bgl_metrics import binary_metrics, counts, prf

VIEWS = ("structural", "semantic", "temporal")
BASE_METHODS = ("structural", "semantic", "temporal", "equal", "rank", "reliability")
METHODS = BASE_METHODS + ("static",)
GRID_STEP = 0.1
THRESHOLD_GRID = {"window": (1000, 5000), "min_periods": (200, 500), "k": (2.0, 3.0, 4.0), "min_scale": (0.01, 0.05)}


def simplex_grid(step: float = GRID_STEP) -> list[tuple[float, float, float]]:
    n = int(round(1 / step))
    return [(i / n, j / n, (n - i - j) / n) for i in range(n + 1) for j in range(n + 1 - i)]


def search_static_weights(views: np.ndarray, y_val: np.ndarray, step: float = GRID_STEP):
    """views: (n_val, 3) calibrated view scores on validation rows. Select by validation PR-AUC."""
    rows = [{"w_structural": w[0], "w_semantic": w[1], "w_temporal": w[2],
             "val_pr_auc": float(average_precision_score(y_val, views @ np.array(w)))} for w in simplex_grid(step)]
    table = pd.DataFrame(rows)
    best = int(table["val_pr_auc"].to_numpy().argmax())  # first max in deterministic grid order
    table["selected"] = np.arange(len(table)) == best
    return tuple(table.loc[best, ["w_structural", "w_semantic", "w_temporal"]]), table


def search_threshold(x: np.ndarray, y_val: np.ndarray, train_end: int, val_end: int, grid: dict = THRESHOLD_GRID):
    """x: method score for rows [:val_end] only. Evaluates validation rows [train_end:val_end].
    Selects highest validation F1, then fewest flagged rows, then grid order."""
    assert len(x) == val_end and len(y_val) == val_end - train_end
    rows = []
    for w, mp in itertools.product(grid["window"], grid["min_periods"]):
        med, mad = rolling_med_mad(x, w, mp)
        for k, ms in itertools.product(grid["k"], grid["min_scale"]):
            pred = flags(x, threshold_from_stats(med, mad, k, ms))[train_end:]
            c = counts(y_val, pred)
            rows.append({"window": w, "min_periods": mp, "k": k, "min_scale": ms, "flagged_rows": int(pred.sum()),
                         "alerts_per_1000": 1000.0 * pred.sum() / len(pred), **prf(c), **c})
    table = pd.DataFrame(rows)
    order = table.sort_values(["f1", "flagged_rows"], ascending=[False, True], kind="stable")
    best = order.index[0]
    table["selected"] = table.index == best
    return table.loc[best, ["window", "min_periods", "k", "min_scale"]].to_dict(), table


def best_static_cutoff(x_val: np.ndarray, y_val: np.ndarray) -> float:
    """Fixed cutoff (flag when score >= cutoff) with the highest validation F1; used by the baselines."""
    p, r, t = precision_recall_curve(y_val, x_val)
    f1 = 2 * p[:-1] * r[:-1] / np.maximum(p[:-1] + r[:-1], 1e-12)
    return float(t[f1.argmax()])


def seen_mask(template_ids: np.ndarray, train_end: int) -> np.ndarray:
    """True where the template occurs in the training rows (training templates only)."""
    return np.isin(template_ids, np.unique(template_ids[:train_end]))


def select_configuration(scores: pd.DataFrame, y_val: np.ndarray, train_end: int, val_end: int,
                         grid: dict = THRESHOLD_GRID) -> dict:
    """scores: all 6 base methods + calibrated view columns, rows [:val_end] only."""
    v = scores[[f"view_{n}" for n in VIEWS]].to_numpy()[train_end:val_end]
    weights, wtable = search_static_weights(v, y_val)
    static = scores[[f"view_{n}" for n in VIEWS]].to_numpy() @ np.array(weights)
    cfg, tables, secs = {}, [], {}
    for m in METHODS:
        x = static if m == "static" else scores[m].to_numpy()
        t0 = time.perf_counter()
        cfg[m], t = search_threshold(x, y_val, train_end, val_end, grid)
        secs[m] = time.perf_counter() - t0
        tables.append(t.assign(method=m))
    return {"static_weights": dict(zip(("structural", "semantic", "temporal"), map(float, weights))),
            "thresholds": cfg, "weight_table": wtable, "threshold_table": pd.concat(tables, ignore_index=True),
            "selection_seconds": secs}


def evaluate_locked(cfg: dict, scores: pd.DataFrame, y: np.ndarray, seen: np.ndarray, train_end: int, val_end: int):
    """Apply the frozen config to validation and test. scores: full stream. Returns (predictions, metrics, seen_metrics)."""
    w = np.array([cfg["static_weights"][n] for n in VIEWS])
    n = len(scores)
    cols, metrics, seen_rows = {}, [], []
    for m in METHODS:
        x = scores[[f"view_{v}" for v in VIEWS]].to_numpy() @ w if m == "static" else scores[m].to_numpy()
        p = cfg["thresholds"][m]
        t0 = time.perf_counter()
        med, mad = rolling_med_mad(x, int(p["window"]), int(p["min_periods"]))
        thr = threshold_from_stats(med, mad, float(p["k"]), float(p["min_scale"]))
        pred = flags(x, thr)
        secs = time.perf_counter() - t0
        cols[f"{m}_score"], cols[f"{m}_threshold"], cols[f"{m}_pred"] = x[train_end:], thr[train_end:], pred[train_end:]
        for split, (a, b) in (("validation", (train_end, val_end)), ("test", (val_end, n))):
            met = binary_metrics(y[a:b], x[a:b], pred[a:b])
            metrics.append({"method": m, "split": split, **met, "runtime_seconds": secs, **{k: p[k] for k in
                            ("window", "min_periods", "k", "min_scale")}})
            for name, mask in (("seen", seen[a:b]), ("unseen", ~seen[a:b])):
                if mask.any():
                    seen_rows.append({"method": m, "split": split, "template_group": name,
                                      **binary_metrics(y[a:b][mask], x[a:b][mask], pred[a:b][mask])})
    split_col = np.where(np.arange(train_end, n) < val_end, "validation", "test")
    preds = pd.DataFrame({"split": split_col, "y_true": y[train_end:], "seen_template": seen[train_end:], **cols})
    return preds, pd.DataFrame(metrics), pd.DataFrame(seen_rows)


def evaluate(scores: pd.DataFrame, y: np.ndarray, seen: np.ndarray, train_end: int, val_end: int,
             cfg: dict | None = None, grid: dict = THRESHOLD_GRID):
    """Full protocol: select on validation only, freeze, then evaluate. y has all rows (train labels unused)."""
    if cfg is None:
        sel = select_configuration(scores.iloc[:val_end], y[train_end:val_end], train_end, val_end, grid)
        cfg = {"static_weights": sel["static_weights"], "thresholds": sel["thresholds"]}
    else:
        sel = None
    return cfg, sel, *evaluate_locked(cfg, scores, y, seen, train_end, val_end)

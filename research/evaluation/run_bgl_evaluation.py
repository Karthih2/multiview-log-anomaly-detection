"""RETIRED (evaluates the old bgl_prep pipeline; final: logsight_run.py). BGL evaluation entry point. Run from research/:  python -m evaluation.run_bgl_evaluation

Order enforces the protocol: (1) select on validation only, (2) write + reload the locked
selection, (3) only then evaluate validation and test with that frozen configuration."""
import json
import time

import numpy as np
import pandas as pd
import psutil
import pyarrow as pa
import pyarrow.parquet as pq

from bgl_prep.data import load_bounds
from bgl_prep.pipeline import PROCESSED, TABLES

from .bgl_data import SOURCES, load_labels, load_scores
from .bgl_selection import GRID_STEP, METHODS, THRESHOLD_GRID, VIEWS, evaluate_locked, seen_mask, select_configuration

SEED, ERROR_SAMPLE = 42, 50
KEY = ["method", "split", "pr_auc", "roc_auc", "precision", "recall", "f1", "fpr", "alerts_per_1000",
       "flagged_rows", "true_anomalies", "false_positives", "false_negatives"]


def peak_mb() -> float:
    mi = psutil.Process().memory_info()
    return round(getattr(mi, "peak_wset", mi.rss) / 2**20, 1)


def sample_errors(preds: pd.DataFrame, seed: int = SEED, k: int = ERROR_SAMPLE) -> list[tuple[str, str, int]]:
    """Bounded, seeded FP/FN picks (kind, method, index into preds) from the locked test predictions."""
    rng = np.random.default_rng(seed)
    t, y = preds["split"].to_numpy() == "test", preds["y_true"].to_numpy()
    picks = []
    for m in METHODS:
        pred = preds[f"{m}_pred"].to_numpy()
        for kind, mask in (("false_positive", t & pred & ~y), ("false_negative", t & ~pred & y)):
            idx = np.flatnonzero(mask)
            picks += [(kind, m, int(i)) for i in np.sort(rng.choice(idx, min(k, len(idx)), replace=False))]
    return picks


def error_samples(preds: pd.DataFrame, row_id: np.ndarray, tid: np.ndarray, train_end: int):
    """Join the picks to message context (component, level, content, timestamp)."""
    picks = sample_errors(preds)
    pos = np.array(sorted({i + train_end for _, _, i in picks}))
    ctx = pq.read_table(PROCESSED / "bgl_cleaned.parquet", columns=["timestamp", "component", "level", "content"]).take(pa.array(pos)).to_pandas()
    ctx.index = pos
    rows = []
    for kind, m, i in picks:
        c = ctx.loc[i + train_end]
        rows.append({"kind": kind, "row_id": int(row_id[i + train_end]), "timestamp": c["timestamp"], "component": c["component"],
                     "level": c["level"], "template_id": int(tid[i + train_end]), "content": str(c["content"])[:300],
                     "method": m, "score": preds[f"{m}_score"].iat[i], "threshold": preds[f"{m}_threshold"].iat[i],
                     "prediction": bool(preds[f"{m}_pred"].iat[i]), "true_label": bool(preds["y_true"].iat[i])})
    out = pd.DataFrame(rows)
    return out[out["kind"] == "false_positive"].drop(columns="kind"), out[out["kind"] == "false_negative"].drop(columns="kind")


def runtime_table(phases: list[dict], total_peak: float) -> pd.DataFrame:
    stage = pd.read_csv(TABLES / "bgl_stage_runtime.csv")
    sem = pd.read_csv(TABLES / "bgl_semantic_summary.csv").set_index("metric")["value"]
    rows = [{"phase": f"pipeline:{r.stage}", "seconds": r.seconds,
             "peak_memory_mb": sem["peak_memory_mb"] if r.stage == "semantic" else "not measured"} for r in stage.itertuples()]
    rows += [{"phase": f"evaluation:{p['phase']}", "seconds": round(p["seconds"], 1), "peak_memory_mb": "not measured"} for p in phases]
    rows.append({"phase": "evaluation:total (process peak)", "seconds": round(sum(p["seconds"] for p in phases), 1), "peak_memory_mb": total_peak})
    return pd.DataFrame(rows)


def run() -> None:
    bounds = load_bounds()
    train_end, val_end = bounds["train"][1], bounds["validation"][1]
    phases = []

    def timed(name, fn):
        t0 = time.perf_counter()
        out = fn()
        phases.append({"phase": name, "seconds": time.perf_counter() - t0})
        return out

    scores, row_id, tid = timed("load_scores", load_scores)
    y = timed("load_labels", lambda: load_labels(row_id))
    seen = seen_mask(tid, train_end)

    # 1) validation-only selection: scores [:val_end], validation labels only
    sel = timed("validation_selection", lambda: select_configuration(scores.iloc[:val_end], y[train_end:val_end], train_end, val_end))
    cfg = {"static_weights": sel["static_weights"], "thresholds": sel["thresholds"]}
    # 2) lock: write, then reload from disk so evaluation uses exactly what was frozen
    locked = {"protocol": "weights/thresholds/operating point selected on validation labels only; test labels used once, after lock",
              "selection_criteria": {"static_weights": f"max validation PR-AUC over simplex grid step {GRID_STEP}",
                                     "thresholds": "max validation F1, tie -> fewest flagged rows, tie -> grid order"},
              "threshold_grid": {k: list(v) for k, v in THRESHOLD_GRID.items()}, "seeds": {"error_sample": SEED},
              "split_bounds": {k: list(v) for k, v in bounds.items()}, "source_artifacts": SOURCES + ["bgl_semantic_raw_scores.parquet"],
              "static_weights": cfg["static_weights"], "thresholds": {m: {k: (int(v) if k in ("window", "min_periods") else float(v))
                                                                          for k, v in p.items()} for m, p in cfg["thresholds"].items()}}
    (PROCESSED / "bgl_evaluation_selection.json").write_text(json.dumps(locked, indent=2))
    frozen = json.loads((PROCESSED / "bgl_evaluation_selection.json").read_text())
    # 3) locked evaluation
    preds, metrics, seen_metrics = timed("locked_evaluation", lambda: evaluate_locked(frozen, scores, y, seen, train_end, val_end))
    preds.insert(0, "row_id", row_id[train_end:])
    preds.to_parquet(PROCESSED / "bgl_evaluation_predictions.parquet", index=False)

    sel["weight_table"].to_csv(TABLES / "bgl_static_fusion_weight_search.csv", index=False)
    sel["threshold_table"].to_csv(TABLES / "bgl_threshold_validation_search.csv", index=False)
    chosen = sel["threshold_table"][sel["threshold_table"]["selected"]].set_index("method")
    ms = chosen.loc[list(METHODS)].reset_index()[["method", "window", "min_periods", "k", "min_scale", "f1", "precision", "recall",
                                                    "flagged_rows", "alerts_per_1000"]].add_prefix("val_").rename(
        columns={"val_method": "method", "val_window": "window", "val_min_periods": "min_periods", "val_k": "k", "val_min_scale": "min_scale"})
    for v in VIEWS:
        ms[f"static_w_{v}"] = np.where(ms["method"] == "static", sel["static_weights"][v], np.nan)
    ms["selection_seconds"] = ms["method"].map(sel["selection_seconds"])
    ms["selected_using"] = "validation labels only"
    ms.to_csv(TABLES / "bgl_validation_model_selection.csv", index=False)

    metrics[metrics["split"] == "validation"].to_csv(TABLES / "bgl_evaluation_metrics_validation.csv", index=False)
    metrics[metrics["split"] == "test"].to_csv(TABLES / "bgl_evaluation_metrics_test.csv", index=False)
    metrics[metrics["method"].isin(VIEWS)][KEY].to_csv(TABLES / "bgl_per_view_ablation.csv", index=False)
    val = metrics[metrics["split"] == "validation"].set_index("method")
    best_view = val.loc[list(VIEWS), "pr_auc"].idxmax()  # chosen on validation only
    fa = metrics[metrics["method"].isin(["equal", "rank", "reliability", "static"])][KEY].copy()
    ref = metrics[metrics["method"] == best_view].set_index("split")["pr_auc"]
    fa["best_single_view_by_validation_pr_auc"] = best_view
    fa["pr_auc_delta_vs_that_view"] = fa["pr_auc"].to_numpy() - fa["split"].map(ref).to_numpy()
    fa.to_csv(TABLES / "bgl_fusion_ablation.csv", index=False)
    seen_metrics[["method", "split", "template_group", "rows", *KEY[2:]]].to_csv(TABLES / "bgl_seen_unseen_metrics.csv", index=False)

    fp, fn = timed("error_analysis", lambda: error_samples(preds.reset_index(drop=True), row_id, tid, train_end))
    fp.to_csv(TABLES / "bgl_error_analysis_false_positives.csv", index=False)
    fn.to_csv(TABLES / "bgl_error_analysis_false_negatives.csv", index=False)
    status = pd.read_csv(TABLES / "bgl_parser_evaluation_status.csv").set_index("metric")["value"]
    assert status["status"] == "unavailable", "parser status must stay unavailable without annotated templates"
    runtime_table(phases, peak_mb()).to_csv(TABLES / "bgl_runtime_resources.csv", index=False)


if __name__ == "__main__":
    run()

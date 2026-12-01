"""Fresh-process verification of the BGL evaluation outputs. Run from research/:
  python -m evaluation.verify_bgl_evaluation            # pass 1: reopen saved outputs, recompute, cross-check
  python -m evaluation.verify_bgl_evaluation --alter    # pass 2: alter test labels only, rerun the protocol
"""
import json
import sys

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from sklearn.metrics import average_precision_score

from bgl_prep.data import load_bounds
from bgl_prep.pipeline import PROCESSED, TABLES
from bgl_prep.threshold import flags, rolling_med_mad, threshold_from_stats

from .bgl_data import SOURCES, load_labels, load_scores
from .bgl_selection import METHODS, VIEWS, evaluate, seen_mask

TABLE_FILES = ["bgl_validation_model_selection", "bgl_static_fusion_weight_search", "bgl_threshold_validation_search",
               "bgl_evaluation_metrics_validation", "bgl_evaluation_metrics_test", "bgl_per_view_ablation", "bgl_fusion_ablation",
               "bgl_seen_unseen_metrics", "bgl_runtime_resources", "bgl_error_analysis_false_positives",
               "bgl_error_analysis_false_negatives", "bgl_parser_evaluation_status"]


def reporter():
    errs: list[str] = []

    def check(ok, msg):
        print(("PASS " if ok else "FAIL ") + msg)
        if not ok:
            errs.append(msg)
    return errs, check


def scores_x(scores: pd.DataFrame, cfg: dict, m: str) -> np.ndarray:
    w = np.array([cfg["static_weights"][v] for v in VIEWS])
    return scores[[f"view_{v}" for v in VIEWS]].to_numpy() @ w if m == "static" else scores[m].to_numpy()


def pass_disk() -> int:
    errs, check = reporter()
    b = load_bounds()
    te, ve, n = b["train"][1], b["validation"][1], b["test"][1]
    cfg = json.loads((PROCESSED / "bgl_evaluation_selection.json").read_text())
    preds = pd.read_parquet(PROCESSED / "bgl_evaluation_predictions.parquet")
    T = {t: pd.read_csv(TABLES / f"{t}.csv") for t in TABLE_FILES}
    check(all((TABLES / f"{t}.csv").exists() for t in TABLE_FILES) and not list(TABLES.glob("*.md")), "12 evaluation tables present, no markdown results")
    check(all((PROCESSED / s).exists() for s in cfg["source_artifacts"]) and set(SOURCES) <= set(cfg["source_artifacts"]), "selection JSON source artifacts exist")
    check({k: tuple(v) for k, v in cfg["split_bounds"].items()} == {k: tuple(v) for k, v in b.items()}, "selection JSON split bounds == split_indices.json")
    check("seeds" in cfg and "threshold_grid" in cfg and "selection_criteria" in cfg, "selection JSON records seeds, grid and criteria")
    wsum = sum(cfg["static_weights"].values())
    check(abs(wsum - 1) < 1e-12 and min(cfg["static_weights"].values()) >= 0, "static weights non-negative, sum to 1")
    grid = cfg["threshold_grid"]
    check(all(cfg["thresholds"][m]["window"] in grid["window"] and cfg["thresholds"][m]["k"] in grid["k"] and
              cfg["thresholds"][m]["min_periods"] in grid["min_periods"] and cfg["thresholds"][m]["min_scale"] in grid["min_scale"] for m in METHODS),
          "selected threshold parameters lie in the declared grid")

    ids = pd.read_parquet(PROCESSED / "bgl_cleaned.parquet", columns=["row_id"])["row_id"].to_numpy()
    check(len(preds) == n - te and np.array_equal(preds["row_id"].to_numpy(), ids[te:]), "predictions: row count and row_id == Section 1 rows after train")
    exp = np.where(np.arange(te, n) < ve, "validation", "test")
    check((preds["split"].to_numpy() == exp).all(), "predictions: split alignment")
    check(all(f"{m}_{c}" in preds.columns for m in METHODS for c in ("score", "threshold", "pred")), "predictions: all methods have score/threshold/pred")

    wt = T["bgl_static_fusion_weight_search"]
    sel_w = wt[wt["selected"]].iloc[0]
    check(len(wt) == 66 and wt["selected"].sum() == 1 and sel_w["val_pr_auc"] == wt["val_pr_auc"].max(), "weight search: 66-point grid, selected = max validation PR-AUC")
    check(np.allclose([sel_w[f"w_{v}"] for v in VIEWS], [cfg["static_weights"][v] for v in VIEWS]), "weight search selection == JSON weights")
    ts = T["bgl_threshold_validation_search"]
    for m in METHODS:
        t = ts[ts["method"] == m]
        p = t[t["selected"]].iloc[0]
        ok = (t["selected"].sum() == 1 and p["f1"] == t["f1"].max() and p["flagged_rows"] == t[t["f1"] == t["f1"].max()]["flagged_rows"].min()
              and all(p[k] == cfg["thresholds"][m][k] for k in ("window", "min_periods", "k", "min_scale")))
        check(ok, f"threshold search ({m}): selected = max val F1 (fewest alerts on tie) and == JSON")
    ms = T["bgl_validation_model_selection"].set_index("method")
    check(all(ms.loc[m, "k"] == cfg["thresholds"][m]["k"] and ms.loc[m, "window"] == cfg["thresholds"][m]["window"] for m in METHODS), "model-selection table == JSON")

    mv, mt = T["bgl_evaluation_metrics_validation"], T["bgl_evaluation_metrics_test"]
    check(len(mv) == len(mt) == len(METHODS) and set(mv["split"]) == {"validation"} and set(mt["split"]) == {"test"}, "metrics tables: 7 methods per split")
    y = preds["y_true"].to_numpy(bool)
    for split, tab in (("validation", mv), ("test", mt)):
        msk = (preds["split"] == split).to_numpy()
        for m in METHODS:
            r = tab[tab["method"] == m].iloc[0]
            pr, sc, yy = preds[f"{m}_pred"].to_numpy(bool)[msk], preds[f"{m}_score"].to_numpy()[msk], y[msk]
            tp, fp, fn = int((yy & pr).sum()), int((~yy & pr).sum()), int((yy & ~pr).sum())
            prec, rec = tp / max(tp + fp, 1), tp / max(tp + fn, 1)
            ok = (r["flagged_rows"] == pr.sum() and r["true_positives"] == tp and r["false_positives"] == fp and r["false_negatives"] == fn
                  and np.isclose(r["precision"], prec) and np.isclose(r["recall"], rec) and np.isclose(r["alerts_per_1000"], 1000 * pr.sum() / msk.sum())
                  and np.isclose(r["pr_auc"], average_precision_score(yy, sc)) and r["true_anomalies"] == yy.sum()
                  and r["window"] == cfg["thresholds"][m]["window"] and r["k"] == cfg["thresholds"][m]["k"])
            check(ok, f"{split} {m}: metrics recomputed from predictions and locked config agree")
    sv = mv.set_index("method")["pr_auc"]
    check(np.isclose(sv["static"], sel_w["val_pr_auc"]), "validation PR-AUC of static fusion == weight-search value")

    scores, _, tid = load_scores()
    for m in METHODS:
        x = scores_x(scores, cfg, m)
        p = cfg["thresholds"][m]
        med, mad = rolling_med_mad(x, p["window"], p["min_periods"])
        thr = threshold_from_stats(med, mad, p["k"], p["min_scale"])
        check(np.allclose(thr[te:], preds[f"{m}_threshold"].to_numpy(), equal_nan=True) and np.array_equal(flags(x, thr)[te:], preds[f"{m}_pred"].to_numpy(bool)),
              f"{m}: thresholds/predictions == locked config applied to stream")
        med2, mad2 = rolling_med_mad(x[:ve], p["window"], p["min_periods"])
        t2 = threshold_from_stats(med2, mad2, p["k"], p["min_scale"])
        check(np.allclose(t2[te:], thr[te:ve], equal_nan=True), f"{m}: validation thresholds unchanged when test rows are removed (causal)")
    seen = seen_mask(tid, te)
    check(np.array_equal(preds["seen_template"].to_numpy(bool), seen[te:]), "seen/unseen membership == training templates only")
    su = T["bgl_seen_unseen_metrics"]
    ok = True
    for _, r in su.iterrows():
        msk = (preds["split"] == r["split"]).to_numpy() & (preds["seen_template"].to_numpy(bool) == (r["template_group"] == "seen"))
        ok &= r["rows"] == msk.sum() and r["flagged_rows"] == preds[f"{r['method']}_pred"].to_numpy(bool)[msk].sum()
    check(bool(ok) and set(su["template_group"]) == {"seen", "unseen"}, "seen/unseen table rows and flags match predictions")

    pidx = pd.Series(np.arange(len(preds)), index=preds["row_id"].to_numpy())
    for kind, tab in (("false_positive", T["bgl_error_analysis_false_positives"]), ("false_negative", T["bgl_error_analysis_false_negatives"])):
        i = pidx.loc[tab["row_id"]].to_numpy()
        ok = all(np.isclose(preds[f"{m}_score"].to_numpy()[ix], s) and np.isclose(preds[f"{m}_threshold"].to_numpy()[ix], t, equal_nan=True)
                 and bool(preds[f"{m}_pred"].to_numpy()[ix]) == pr and bool(preds["y_true"].to_numpy()[ix]) == yt
                 for ix, m, s, t, pr, yt in zip(i, tab["method"], tab["score"], tab["threshold"], tab["prediction"], tab["true_label"]))
        check(ok and (preds["split"].to_numpy()[i] == "test").all(), f"{kind} samples match saved predictions (test rows)")
        want = (kind == "false_positive")
        check((tab["prediction"] == want).all() and (tab["true_label"] == (not want)).all() and tab.groupby("method").size().max() <= 50, f"{kind} samples: correct error type, bounded per method")
        pos = np.searchsorted(ids, tab["row_id"].to_numpy())
        ctx = pq.read_table(PROCESSED / "bgl_cleaned.parquet", columns=["content"]).take(pa.array(pos)).to_pandas()["content"].str.slice(0, 300)
        check((ctx.to_numpy() == tab["content"].astype(str).to_numpy()).all(), f"{kind} samples: content matches cleaned data")
    st = T["bgl_parser_evaluation_status"].set_index("metric")["value"]
    check(st["status"] == "unavailable" and str(st["accuracy_metrics_reported"]) == "False", "parser evaluation status preserved: unavailable")
    rt = T["bgl_runtime_resources"]
    check(any(rt["phase"].str.startswith("pipeline:")) and any(rt["phase"].str.startswith("evaluation:")) and
          set(rt["peak_memory_mb"].astype(str)) >= {"not measured"}, "runtime table combines pipeline + evaluation, unmeasured memory marked")
    out_t = (PROCESSED / "bgl_evaluation_selection.json").stat().st_mtime
    check(all((PROCESSED / f"{s}.parquet").stat().st_mtime < out_t for s in ("bgl_fusion_scores", "bgl_calibrated_view_scores", "bgl_structural_features")),
          "Section 1-4 inputs older than the locked selection (not modified by evaluation)")
    print("RESULT:", "FAILED" if errs else "ALL PASSED")
    return 1 if errs else 0


def pass_alter() -> int:
    errs, check = reporter()
    b = load_bounds()
    te, ve = b["train"][1], b["validation"][1]
    cfg = json.loads((PROCESSED / "bgl_evaluation_selection.json").read_text())
    saved = pd.read_parquet(PROCESSED / "bgl_evaluation_predictions.parquet")
    mv = pd.read_csv(TABLES / "bgl_evaluation_metrics_validation.csv")
    mt = pd.read_csv(TABLES / "bgl_evaluation_metrics_test.csv")
    scores, row_id, tid = load_scores()
    y = load_labels(row_id)
    y_alt = y.copy()
    y_alt[ve:] = ~y_alt[ve:]  # flip ONLY test labels
    check(np.array_equal(y_alt[:ve], y[:ve]) and not np.array_equal(y_alt[ve:], y[ve:]), "only test labels altered")
    cfg2, _, preds, metrics, _ = evaluate(scores, y_alt, seen_mask(tid, te), te, ve)
    check(cfg2["static_weights"] == cfg["static_weights"], "selected static weights unchanged")
    check(all(cfg2["thresholds"][m][k] == cfg["thresholds"][m][k] for m in METHODS for k in ("window", "min_periods", "k", "min_scale")), "selected thresholds/operating points unchanged")
    cols = [f"{m}_{c}" for m in METHODS for c in ("score", "threshold", "pred")]
    check(all(np.allclose(preds[c].to_numpy(float), saved[c].to_numpy(float), equal_nan=True) for c in cols), "validation and test predictions unchanged")
    drop = ["runtime_seconds"]
    v2 = metrics[metrics["split"] == "validation"].reset_index(drop=True).drop(columns=drop)
    check(np.allclose(v2.drop(columns=["method", "split"]).to_numpy(float), mv.drop(columns=drop + ["method", "split"]).to_numpy(float), equal_nan=True), "validation metrics unchanged")
    t2 = metrics[metrics["split"] == "test"].reset_index(drop=True)
    same_cols = ["flagged_rows", "alerts_per_1000", "window", "k", "min_periods", "min_scale"]
    check(np.allclose(t2[same_cols].to_numpy(float), mt[same_cols].to_numpy(float)), "test flagged rows / alert rates / config unchanged")
    check(not np.allclose(t2[["f1", "precision", "recall"]].to_numpy(float), mt[["f1", "precision", "recall"]].to_numpy(float)), "only final test label-based metrics changed")
    print("RESULT:", "FAILED" if errs else "ALL PASSED")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(pass_alter() if "--alter" in sys.argv else pass_disk())

"""LogSight v2 on one dataset: score with the pinned engine copy, then freeze on validation and test once.

    python logsight_run.py --dataset bgl --stage score      # ingest, parse, features, view scores, fusion
    python logsight_run.py --dataset bgl --stage evaluate   # select on validation, write frozen config, test once
    python logsight_run.py --dataset bgl --stage all
    python logsight_run.py --sample some.log --out dir      # score one small file, no labels read

The detector (logsight_engine/) never sees labels; labels are read only by `evaluate`, validation first.
Each stage is resumable (skips if its output exists; --force redoes it) and prints its runtime.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

HERE = Path(__file__).resolve().parent
SEED = 42
VIEWS = ("semantic", "structural", "temporal")
EPS = 1e-9  # same zero-range guard as the app's _min_max


def engine_hash() -> str:
    h = hashlib.sha256()
    for p in sorted((HERE / "logsight_engine").rglob("*.py")):
        h.update(p.relative_to(HERE).as_posix().encode() + p.read_bytes())
    return h.hexdigest()


def _min_max(v: np.ndarray, fit_rows: int) -> np.ndarray:
    ref = v[:fit_rows]
    return (v - ref.min()) / (ref.max() - ref.min() + EPS)


def score_frame(df: pd.DataFrame, train_end: int | None = None) -> dict:
    """The app's stages (cleaned frame -> fused score), step for step, with engine defaults.
    Every fitted object and every normalising range uses rows [:train_end] only."""
    from logsight_engine.detection import reliability as rel
    from logsight_engine.detection import semantic_scoring as sem
    from logsight_engine.detection import structural_scoring as st
    from logsight_engine.detection import temporal_scoring as tp
    from logsight_engine.detection.split import chronological_split
    from logsight_engine.features.semantic import build_semantic_features
    from logsight_engine.features.structural import build_structural_features
    from logsight_engine.features.temporal import build_temporal_features
    from logsight_engine.parse import parse_logs

    timings = {}

    def timed(name, f):
        t0 = time.perf_counter()
        out = f()
        timings[name] = round(time.perf_counter() - t0, 1)
        print(f"  {name}: {timings[name]}s", flush=True)
        return out

    if "template_id" not in df:
        df = timed("parse", lambda: parse_logs(df))
    if train_end is None:
        tr, va, _ = chronological_split(df)
        train_end, val_end = len(tr), len(tr) + len(va)
    else:
        val_end = None
    structural = timed("features_structural", lambda: build_structural_features(df, train_end_idx=train_end))
    temporal = timed("features_temporal", lambda: build_temporal_features(df))
    df = df.drop(columns=["params"])  # not needed again; frees memory before the large embedding array
    emb = timed("features_semantic", lambda: build_semantic_features(df))

    kmeans = timed("fit_semantic", lambda: sem.fit_semantic_prototypes(emb[:train_end]))
    s_sem = timed("score_semantic", lambda: sem.semantic_anomaly_score(emb, kmeans))
    x_train, enc = st.encode_structural(structural.iloc[:train_end], fit=True)
    x_full, _ = st.encode_structural(structural, encoder=enc, fit=False)
    iso, lof = timed("fit_structural", lambda: st.fit_structural_detectors(x_train))
    s_str = timed("score_structural", lambda: st.structural_anomaly_score(x_full, iso, lof, fit_rows=train_end))

    def temporal_view():
        ids = df["template_id"].map({t: i for i, t in enumerate(np.unique(df["template_id"].values))}).values
        model = tp.fit_hmm(ids[:train_end])
        seq = np.nan_to_num(tp.hmm_sequence_score(ids, model), nan=0.0, posinf=0.0, neginf=0.0)
        z = tp.rolling_zscore(temporal["rolling_freq"])
        return (_min_max(seq, train_end) + _min_max(np.abs(z), train_end)) / 2
    s_tmp = timed("score_temporal", temporal_view)

    def fuse():
        r = np.stack([rel.semantic_reliability(emb, kmeans.cluster_centers_),
                      rel.structural_reliability(structural, fit_rows=train_end),
                      rel.temporal_reliability(temporal, fit_rows=train_end)], axis=1)
        w = rel.softmax_weights(r)
        stacked = np.stack([s_sem, s_str, s_tmp], axis=1)
        w = rel.apply_quality_multiplier(w, rel.view_quality_from_scores(stacked[:train_end]))
        return rel.fuse_scores(stacked, w), w
    final, weights = timed("fusion", fuse)
    out = pd.DataFrame({"semantic": s_sem, "structural": s_str, "temporal": s_tmp, "final": final,
                        **{f"w_{v}": weights[:, i] for i, v in enumerate(VIEWS)}})
    return {"scores": out, "train_end": train_end, "val_end": val_end,
            "template_id": df["template_id"].to_numpy(), "timings": timings}


def paths(dataset: str) -> dict[str, Path]:
    proc, tab = HERE / "data/processed" / dataset, HERE / "results/tables" / dataset
    return {"proc": proc, "tab": tab, "scores": proc / "v2_scores.parquet", "split": proc / "v2_split.json",
            "frozen": HERE / "results/runs" / f"{dataset}_frozen_config.json"}


def stage_score(dataset: str, force: bool = False) -> None:
    from logsight_engine.ingest import clean, load_bgl
    cfg, p = yaml.safe_load((HERE / "config/datasets.yaml").read_text())[dataset], paths(dataset)
    if p["scores"].exists() and not force:
        print(f"[score] {p['scores']} exists; skipping (use --force)")
        return
    p["proc"].mkdir(parents=True, exist_ok=True)
    p["tab"].mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    df = clean(load_bgl(str(HERE / cfg["raw"])))
    print(f"[score] {len(df):,} rows ingested in {time.perf_counter() - t0:.0f}s", flush=True)
    labels = (df["label"] != "-").to_numpy()  # kept for `evaluate`; the detector gets a frame without it
    res = score_frame(df.drop(columns=["label"]))
    out = res["scores"].assign(is_anomaly_label=labels, template_id=res["template_id"])
    out.to_parquet(p["scores"], index=False)
    pd.DataFrame([{"stage": k, "seconds": v} for k, v in res["timings"].items()]
                 + [{"stage": "total", "seconds": round(time.perf_counter() - t0, 1)}]).to_csv(
        p["tab"] / "runtime_stages_v2.csv", index=False)
    p["split"].write_text(json.dumps({"train_end": res["train_end"], "val_end": res["val_end"], "n_rows": len(out)}))
    print(f"[score] done in {time.perf_counter() - t0:.0f}s")


def baseline_scores(dataset: str, train_end: int, n_rows: int) -> dict[str, np.ndarray]:
    """Two label-free baselines: templates rare in the learning window, and the log's own level."""
    from logsight_engine.features.structural import build_structural_features
    from logsight_engine.ingest import clean, load_bgl
    cfg = yaml.safe_load((HERE / "config/datasets.yaml").read_text())[dataset]
    df = clean(load_bgl(str(HERE / cfg["raw"]))).drop(columns=["label"])
    ids = pd.read_parquet(paths(dataset)["scores"], columns=["template_id"])["template_id"].to_numpy()
    if not len(df) == len(ids) == n_rows:
        raise ValueError("raw log and saved scores are not row-aligned; rerun --stage score")
    f = build_structural_features(df.assign(template_id=ids, params=[()] * n_rows), train_end_idx=train_end)
    return {"rare_template": -np.log1p(f["template_global_freq"].to_numpy()),
            "log_level": f["level_rank"].to_numpy(dtype=float)}


def stage_evaluate(dataset: str, force: bool = False) -> None:
    from bgl_prep.threshold import flags, rolling_med_mad, threshold_from_stats
    from evaluation.bgl_metrics import binary_metrics
    from evaluation.bgl_selection import best_static_cutoff, search_threshold, seen_mask
    from logsight_engine.detection.threshold import rolling_mad_threshold
    p = paths(dataset)
    if p["frozen"].exists() and not force:
        print(f"[evaluate] {p['frozen']} exists; skipping (use --force)")
        return
    t0 = time.perf_counter()
    sc, split = pd.read_parquet(p["scores"]), json.loads(p["split"].read_text())
    tr, ve, n = split["train_end"], split["val_end"], split["n_rows"]
    methods = {**{v: sc[v].to_numpy() for v in VIEWS}, "logsight": sc["final"].to_numpy()}
    lab = sc["is_anomaly_label"].to_numpy()
    y_val = lab[tr:ve]  # validation labels only; test labels are not touched until the freeze below

    chosen, grid_rows = {}, []
    for m, x in methods.items():  # thresholds chosen on validation only
        best, table = search_threshold(x[:ve], y_val, tr, ve)
        chosen[m] = {k: (int(v) if k in ("window", "min_periods") else float(v)) for k, v in best.items()}
        grid_rows.append(table.assign(method=m))
    base = baseline_scores(dataset, tr, n)
    cutoffs = {m: best_static_cutoff(x[tr:ve], y_val) for m, x in base.items()}
    pd.concat(grid_rows).round(4).to_csv(p["tab"] / "threshold_search_validation.csv", index=False)
    frozen = {"dataset": dataset,
              "protocol": "fit on first 60% (learning window); thresholds chosen on validation labels only; "
                          "test evaluated once after this file was written; the detector never reads labels",
              "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "seed": SEED,
              "engine_sha256": engine_hash(), "split": split, "views": list(VIEWS),
              "thresholds_val_tuned": chosen,
              "baseline_cutoffs_val_tuned": cutoffs,
              "threshold_app_default": {"method": "logsight", "window": 200, "lam": 1.5,
                                        "source": "engine rolling_mad_threshold defaults, no labels"}}
    p["frozen"].parent.mkdir(parents=True, exist_ok=True)
    p["frozen"].write_text(json.dumps(frozen, indent=2))
    frozen = json.loads(p["frozen"].read_text())  # evaluation below uses exactly what was written

    seen = seen_mask(sc["template_id"].to_numpy(), tr)
    rows, sub = [], []

    def add(m, op, x, pred):
        for split_name, (a, b) in (("validation", (tr, ve)), ("test", (ve, n))):
            rows.append({"method": m, "operating_point": op, "split": split_name,
                         **binary_metrics(lab[a:b], x[a:b], pred[a:b])})
            for g, mask in (("seen", seen[a:b]), ("unseen", ~seen[a:b])):
                if mask.any():
                    sub.append({"method": m, "operating_point": op, "split": split_name, "template_group": g,
                                **binary_metrics(lab[a:b][mask], x[a:b][mask], pred[a:b][mask])})

    for m, x in methods.items():
        c = frozen["thresholds_val_tuned"][m]
        med, mad = rolling_med_mad(x, c["window"], c["min_periods"])
        add(m, "val_tuned", x, flags(x, threshold_from_stats(med, mad, c["k"], c["min_scale"])))
    for m, x in base.items():
        add(m, "val_tuned_static", x, x >= frozen["baseline_cutoffs_val_tuned"][m])
    d = frozen["threshold_app_default"]
    _, app_flags = rolling_mad_threshold(methods["logsight"], window=d["window"], lam=d["lam"])
    add("logsight", "app_default", methods["logsight"], app_flags)
    drop = ["true_positives", "false_positives", "false_negatives", "true_negatives"]
    pd.DataFrame(rows).drop(columns=drop).round(4).to_csv(p["tab"] / "main_results_v2.csv", index=False)
    pd.DataFrame(sub).drop(columns=drop).round(4).to_csv(p["tab"] / "seen_unseen_v2.csv", index=False)
    print(f"[evaluate] done in {time.perf_counter() - t0:.0f}s -> {p['tab']}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="bgl")
    ap.add_argument("--stage", choices=["score", "evaluate", "all"], default="all")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--sample", type=Path, help="score one small file (no labels read); writes scores.npy to --out")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    if a.sample:
        from logsight_engine.ingest import clean, load_bgl
        res = score_frame(clean(load_bgl(str(a.sample))).drop(columns=["label"]))
        a.out.mkdir(parents=True, exist_ok=True)
        np.save(a.out / "scores.npy", res["scores"][[*VIEWS, "final"]].to_numpy())
        return 0
    if a.stage in ("score", "all"):
        stage_score(a.dataset, a.force)
    if a.stage in ("evaluate", "all"):
        stage_evaluate(a.dataset, a.force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

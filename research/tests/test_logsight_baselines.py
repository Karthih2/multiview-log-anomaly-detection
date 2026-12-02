"""Baselines and a synthetic dry run of the one-shot evaluate stage (no real labels, no torch)."""
import json

import numpy as np
import pandas as pd

import logsight_run
from evaluation.bgl_selection import best_static_cutoff


def test_static_cutoff_maximises_f1():
    x = np.array([0.0, 1.0, 2.0, 3.0])
    y = np.array([False, False, True, True])
    assert best_static_cutoff(x, y) == 2.0


def test_evaluate_dry_run_includes_baselines_and_ignores_test_labels(tmp_path, monkeypatch):
    n, tr, ve = 4000, 2400, 3200
    rng = np.random.default_rng(0)
    y = rng.random(n) < 0.1
    sc = pd.DataFrame({c: rng.random(n) + y for c in ("semantic", "structural", "temporal", "final")})
    sc = sc.assign(is_anomaly_label=y, template_id=rng.integers(0, 50, n))
    base = {"rare_template": rng.random(n), "log_level": y * 5.0}
    monkeypatch.setattr(logsight_run, "baseline_scores", lambda *a: base)

    def run(frame, name):
        d = tmp_path / name
        d.mkdir()
        p = {"scores": d / "s.parquet", "split": d / "split.json", "frozen": d / "frozen.json", "tab": d}
        frame.to_parquet(p["scores"], index=False)
        p["split"].write_text(json.dumps({"train_end": tr, "val_end": ve, "n_rows": n}))
        monkeypatch.setattr(logsight_run, "paths", lambda _: p)
        logsight_run.stage_evaluate("bgl")
        return json.loads(p["frozen"].read_text()), pd.read_csv(d / "main_results_v2.csv")

    frozen, results = run(sc, "a")
    flipped = sc.assign(is_anomaly_label=np.r_[y[:ve], ~y[ve:]])
    frozen2, _ = run(flipped, "b")
    assert {"rare_template", "log_level"} <= set(results.method)
    assert set(results[results.method == "log_level"].split) == {"validation", "test"}
    for key in ("thresholds_val_tuned", "baseline_cutoffs_val_tuned"):
        assert frozen[key] == frozen2[key]  # test labels cannot change anything selected

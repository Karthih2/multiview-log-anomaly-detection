"""Evaluation-readiness guards: label isolation, required inputs, output alignment."""
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
P = ROOT / "data/processed"
REQUIRED = ["bgl_cleaned", "bgl_parsed", "bgl_structural_features", "bgl_structural_raw_scores",
            "bgl_semantic_raw_scores", "bgl_temporal_features", "bgl_temporal_raw_scores",
            "bgl_calibrated_view_scores", "bgl_fusion_scores", "bgl_fusion_weights", "bgl_threshold_outputs"]
ROW_LEVEL = REQUIRED[1:]
SECTION_MODULES = sorted(p for p in (ROOT / "bgl_prep").glob("*.py") if not p.name.startswith("verify"))
needs_outputs = pytest.mark.skipif(not all((P / f"{n}.parquet").exists() for n in REQUIRED), reason="outputs not built")


def test_sections_1_to_4_code_never_mentions_labels():
    assert SECTION_MODULES
    for p in SECTION_MODULES:
        assert not re.search(r"label|is_anomaly", p.read_text(), re.I), p.name


def test_runner_uses_only_bgl_prep_modules_and_no_legacy_engine():
    import run_pipeline
    assert all(m.startswith("bgl_prep.") for _, m, _ in run_pipeline.STAGES)
    assert not re.search(r"^\s*(import|from)\s+(engine|evaluation)", (ROOT / "run_pipeline.py").read_text(), re.M)


def test_label_table_generator_lives_in_evaluation():
    assert (ROOT / "evaluation/bgl_label_distribution.py").exists()
    assert not any("label_distribution" in p.read_text() for p in SECTION_MODULES)


@needs_outputs
def test_required_evaluation_inputs_exist():
    assert all((P / f"{n}.parquet").exists() for n in REQUIRED) and (P / "split_indices.json").exists()


@needs_outputs
def test_no_label_or_anomaly_columns_in_any_output():
    for n in REQUIRED:
        names = pq.read_schema(P / f"{n}.parquet").names
        assert not any("label" in c or "anomal" in c for c in names), n


@needs_outputs
def test_row_level_outputs_share_row_id_and_split():
    from bgl_prep.data import SPLITS, load_bounds
    ids = pd.read_parquet(P / "bgl_cleaned.parquet", columns=["row_id"])["row_id"].to_numpy()
    bounds = load_bounds()
    exp = np.empty(len(ids), dtype=object)
    for k in SPLITS:
        exp[bounds[k][0]:bounds[k][1]] = k
    for n in ROW_LEVEL:
        d = pd.read_parquet(P / f"{n}.parquet", columns=["row_id", "split"])
        assert np.array_equal(d["row_id"].to_numpy(), ids), n
        assert (d["split"].astype(str).to_numpy() == exp).all(), n


@needs_outputs
def test_duplicate_policy_and_manifest_present_and_consistent():
    T = ROOT / "results/tables"
    dup = pd.read_csv(T / "bgl_duplicate_policy.csv").set_index("metric")["value"]
    n = pq.read_metadata(P / "bgl_cleaned.parquet").num_rows
    assert dup["policy"] == "preserve" and int(dup["rows_after"]) == int(dup["rows_before"]) == n
    assert int(dup["groups_spanning_multiple_splits"]) == 0
    man = pd.read_csv(T / "bgl_run_manifest.csv")
    keys = set(zip(man["section"], man["key"]))
    for k in [("dataset", "sha256"), ("counts", "cleaned_rows"), ("duplicates", "policy"), ("split", "train_rows"),
              ("drain3", "drain_sim_th"), ("seeds", "kmeans"), ("package", "pandas"), ("environment", "os"),
              ("environment", "python"), ("environment", "executed_utc")]:
        assert k in keys, k
    rt = pd.read_csv(T / "bgl_stage_runtime.csv")
    assert (rt["exit_code"] == 0).all()

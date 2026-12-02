"""RETIRED: reads outputs of the old bgl_prep pipeline; no command or endpoint calls it.

Loads the research pipeline's saved full-dataset outputs (default: ``application/artifacts``).

Root-cause analysis is not in those files, so it is recomputed from the saved anomaly flags.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from app.core.pipeline_config import PipelineConfig
from app.pipeline import stages
from app.pipeline.result import PipelineResult, ViewScores
from app.pipeline.runner import StageCallback

ARTIFACT_STAGES = ("load_artifacts", "root_cause")
FILES = ("bgl_parsed.parquet", "bgl_cleaned.parquet", "bgl_calibrated_view_scores.parquet",
         "bgl_fusion_scores.parquet", "bgl_fusion_weights.parquet", "bgl_threshold_outputs.parquet",
         "bgl_structural_features.parquet", "split_indices.json")
VIEWS = ("semantic", "structural", "temporal")
BUCKETS = ((0.98, "CRITICAL"), (0.85, "HIGH"), (0.50, "MEDIUM"), (0.0, "LOW"))


def _read(directory: Path, name: str, columns: list[str]) -> pd.DataFrame:
    return pd.read_parquet(directory / name, columns=columns)


def _severity(final: np.ndarray, flagged: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Severity is the fused score of flagged lines, bucketed by quantile of the flagged scores."""
    score = np.where(flagged, final, 0.0)
    cuts = [(np.quantile(score[flagged], q), name) for q, name in BUCKETS] if flagged.any() else []
    bucket = np.full(len(score), "NONE", dtype=object)
    for cut, name in reversed(cuts):
        bucket[flagged & (score >= cut)] = name
    return score, bucket.astype(str)


def load_artifacts(directory: Path, cfg: PipelineConfig, on_stage: StageCallback) -> PipelineResult:
    on_stage("load_artifacts")
    missing = [f for f in FILES if not (directory / f).is_file()]
    if missing:
        raise FileNotFoundError(f"Missing research outputs in {directory}: {', '.join(missing)}")
    df = _read(directory, FILES[0], ["timestamp", "type", "component", "level", "content", "template_id", "template"])
    df["time"] = df["timestamp"]
    cleaned = _read(directory, FILES[1], ["unix_ts", "node"])
    df["timestamp"], df["node"] = cleaned["unix_ts"].values, cleaned["node"].astype(str).values
    view = _read(directory, FILES[2], [f"view_{v}" for v in VIEWS])
    fusion = _read(directory, FILES[3], ["reliability"])["reliability"].values
    weights = _read(directory, FILES[4], [f"w_{v}" for v in VIEWS]).values
    out = _read(directory, FILES[5], ["reliability_threshold", "reliability_flag"])
    freq = _read(directory, FILES[6], ["train_template_freq"])["train_template_freq"].values
    splits = json.loads((directory / FILES[7]).read_text(encoding="utf-8"))["splits"]
    if any(len(a) != len(df) for a in (view, fusion, weights, out, freq)):
        raise ValueError(f"Research outputs are not row-aligned ({len(df)} rows in {FILES[0]}).")
    flagged = out["reliability_flag"].values
    score, bucket = _severity(fusion, flagged)
    on_stage("root_cause")
    return PipelineResult(
        events=df, templates=stages.template_table(df, freq),
        train_end_idx=splits["train"]["end"], val_end_idx=splits["validation"]["end"],
        scores=ViewScores(*(view[f"view_{v}"].values for v in VIEWS)), weights=weights,
        final_scores=fusion, is_anomaly=flagged, severity_score=score, severity_bucket=bucket,
        threshold=out["reliability_threshold"].values,
        rca=stages.analyse_root_cause(df, flagged, score, cfg))

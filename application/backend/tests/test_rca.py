"""Incident chaining and root-cause ranking on a hand-checked case (no torch)."""
import numpy as np
import pandas as pd

from app.core.pipeline_config import load_pipeline_config
from app.pipeline import stages


def test_incidents_chain_and_earliest_severe_component_ranks_first():
    minutes = [0, 8, 16, 60, 61]  # first three chain through 8-minute gaps
    df = pd.DataFrame({
        "time": pd.Timestamp("2005-06-03") + pd.to_timedelta(minutes, unit="min"),
        "component": ["KERNEL", "APP", "APP", "MMCS", "MMCS"],
        "template_id": [1, 2, 2, 3, 3],
    })
    severity = np.array([0.9, 0.4, 0.4, 0.5, 0.5])
    rca = stages.analyse_root_cause(df, np.ones(5, dtype=bool), severity, load_pipeline_config())

    assert rca.incident_ids.tolist() == [1, 1, 1, 2, 2]
    first = rca.rankings[rca.rankings.incident_id == 1].set_index("rank")
    assert first.loc[1, "component"] == "KERNEL"
    assert rca.rankings[rca.rankings.incident_id == 2]["component"].tolist() == ["MMCS"]
    assert rca.cooccurrence[["component_a", "component_b", "cooccurrence_count"]].values.tolist() == [["APP", "KERNEL", 1]]


def test_no_flags_means_no_root_cause():
    df = pd.DataFrame({"time": [pd.Timestamp("2005-06-03")], "component": ["APP"], "template_id": [1]})
    assert stages.analyse_root_cause(df, np.zeros(1, dtype=bool), np.zeros(1), load_pipeline_config()) is None

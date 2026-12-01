"""Stage A: parse cleaned BGL chronologically, write parsed parquet + parser tables."""
import json
import time

import pandas as pd

from .data import SPLITS, load_bounds, load_cleaned, split_column
from .drain import DRAIN_CONFIG, parse_frame
from .pipeline import PROCESSED, TABLES

EVAL_STATUS = [
    ("status", "unavailable"),
    ("reason", "no annotated BGL template ground truth in research/ (searched raw, processed, samples)"),
    ("ground_truth_found", False),
    ("accuracy_metrics_reported", False),
    ("needed_action", "user must approve downloading/adding an external annotated BGL source"),
]


def template_summary(parsed: pd.DataFrame) -> pd.DataFrame:
    g = parsed.groupby("template_id", sort=True)
    out = pd.DataFrame({
        "final_template": g["template"].last(),
        "n_template_versions": g["template"].nunique(),
        "rows": g.size(),
        "first_seen": g["timestamp"].min(),
        "first_split": parsed.loc[g["timestamp"].idxmin(), "split"].astype(str).to_numpy(),
        "mean_param_count": g["param_count"].mean()})
    for s in SPLITS:
        out[f"rows_{s}"] = parsed.loc[parsed["split"] == s].groupby("template_id").size().reindex(out.index, fill_value=0)
    out["final_template"] = out["final_template"].str.replace(
        r"[\x00-\x1f\x7f]", lambda m: f"\\x{ord(m.group()):02x}", regex=True)  # NUL breaks csv
    return out.reset_index()


def audit(parsed: pd.DataFrame, misaligned: int, seconds: float, n_input: int) -> pd.DataFrame:
    rows = [("input_rows", n_input), ("parsed_rows", len(parsed)),
            ("timestamp_sorted", bool(parsed["timestamp"].is_monotonic_increasing)),
            ("null_template_id", int(parsed["template_id"].isna().sum())),
            ("empty_template", int((parsed["template"].str.len() == 0).sum())),
            ("param_alignment_failures", misaligned),
            ("n_templates", int(parsed["template_id"].nunique())),
            ("param_count_min", int(parsed["param_count"].min())),
            ("param_count_max", int(parsed["param_count"].max())),
            ("param_count_mean", float(parsed["param_count"].mean())),
            ("parse_seconds", round(seconds, 1)),
            ("drain_config", json.dumps(DRAIN_CONFIG)),
            ("template_text", "row-time template (causal); final text in bgl_template_summary"),
            ("template_summary_csv", "control characters in templates escaped as \\xNN"),
            ("ordering","parsed in (timestamp,row_id) order from Section 1")]
    for s in SPLITS:
        sub = parsed[parsed["split"] == s]
        rows += [(f"rows_{s}", len(sub)), (f"templates_{s}", int(sub["template_id"].nunique()))]
    return pd.DataFrame(rows, columns=["metric", "value"])


def run() -> pd.DataFrame:
    TABLES.mkdir(parents=True, exist_ok=True)
    df = load_cleaned()
    df["split"] = split_column(len(df), load_bounds())
    t0 = time.time()
    parsed, misaligned = parse_frame(df)
    secs = time.time() - t0
    parsed.to_parquet(PROCESSED / "bgl_parsed.parquet", index=False)
    audit(parsed, misaligned, secs, len(df)).to_csv(TABLES / "bgl_parser_audit.csv", index=False)
    pd.DataFrame(EVAL_STATUS, columns=["metric", "value"]).to_csv(TABLES / "bgl_parser_evaluation_status.csv", index=False)
    template_summary(parsed).to_csv(TABLES / "bgl_template_summary.csv", index=False)
    return parsed


if __name__ == "__main__":
    run()

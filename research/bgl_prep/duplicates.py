"""Exact-duplicate event policy (row_id ignored). Decision: PRESERVE."""
import numpy as np
import pandas as pd

from .data import SPLITS, load_bounds
from .pipeline import PROCESSED, TABLES

POLICY = "preserve"
RATIONALE = ("duplicates are consecutive raw lines with the same microsecond timestamp: valid repeated "
             "log events; removing them would alter template frequencies; split cuts never separate "
             "equal timestamps so no train/test leakage")


def policy_table(cleaned: pd.DataFrame, bounds: dict) -> pd.DataFrame:
    cols = [c for c in cleaned.columns if c != "row_id"]
    dup = cleaned.duplicated(cols, keep=False)
    g = cleaned[dup].groupby(cols, observed=True, sort=False)["row_id"]
    span = g.agg(lambda r: int(r.max() - r.min()) + 1 - len(r))
    pos = cleaned.index.to_numpy()
    split_of = np.searchsorted([bounds[s][1] for s in SPLITS], pos, side="right")  # 0=train,1=validation,2=test
    n_splits = pd.Series(split_of[dup.to_numpy()]).groupby(
        cleaned[dup].groupby(cols, observed=True, sort=False).ngroup().to_numpy()).nunique()
    n = len(cleaned)
    rows = [("policy", POLICY), ("rationale", RATIONALE), ("compared_columns", ",".join(cols)),
            ("rows_before", n), ("rows_after", n), ("duplicate_groups", int(g.ngroups)),
            ("rows_in_duplicate_groups", int(dup.sum())), ("extra_copies", int(cleaned.duplicated(cols).sum())),
            ("extra_copy_fraction", float(cleaned.duplicated(cols).mean())),
            ("groups_with_non_consecutive_row_ids", int((span > 0).sum())),
            ("groups_spanning_multiple_splits", int((n_splits > 1).sum()))]
    return pd.DataFrame(rows, columns=["metric", "value"])


def run() -> pd.DataFrame:
    cleaned = pd.read_parquet(PROCESSED / "bgl_cleaned.parquet")
    t = policy_table(cleaned, load_bounds())
    t.to_csv(TABLES / "bgl_duplicate_policy.csv", index=False)
    return t


if __name__ == "__main__":
    run()

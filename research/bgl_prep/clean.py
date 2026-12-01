"""Row-level validity cleaning on parsed fields only."""
import pandas as pd

from .parse import TIME_FORMAT

# BGL ran 2005-06 .. 2006-01; wide bounds only reject garbage dates.
MIN_TS, MAX_TS = pd.Timestamp("2004-01-01"), pd.Timestamp("2007-01-01")
CAT_COLS = ["date", "node", "node_repeat", "type", "component", "level"]


def clean(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (cleaned sorted frame, removed rows with reason). Drops only unusable rows."""
    df = df.copy()
    df["timestamp"] = pd.to_datetime(df["time"], format=TIME_FORMAT, errors="coerce")
    df["unix_ts"] = pd.to_numeric(df["unix_ts"], errors="coerce")
    reason = pd.Series("", index=df.index)
    reason[df["content"].str.strip().eq("")] = "empty_message"
    reason[df["node"].str.strip().eq("")] = "empty_node"
    reason[(df["timestamp"] < MIN_TS) | (df["timestamp"] > MAX_TS)] = "timestamp_out_of_range"
    reason[df["unix_ts"].isna()] = "bad_unix_ts"
    reason[df["timestamp"].isna()] = "bad_timestamp"
    bad = reason != ""
    removed = df.loc[bad, ["row_id"]].assign(reason=reason[bad])
    out = df.loc[~bad].drop(columns="time")
    out["unix_ts"] = out["unix_ts"].astype("int64")
    for c in CAT_COLS:
        out[c] = out[c].astype("category")
    out = out.sort_values(["timestamp", "row_id"], kind="stable", ignore_index=True)
    return out, removed.reset_index(drop=True)

"""Audit table for cleaning."""
import pandas as pd


def data_audit(n_raw: int, parsed: pd.DataFrame, malformed: pd.DataFrame,
               removed: pd.DataFrame, cleaned: pd.DataFrame) -> pd.DataFrame:
    rows = [("raw_lines", n_raw), ("parsed_rows", len(parsed)),
            ("malformed_rows", len(malformed)), ("removed_after_parse", len(removed)),
            ("cleaned_rows", len(cleaned)),
            ("timestamp_min", cleaned["timestamp"].iloc[0]),
            ("timestamp_max", cleaned["timestamp"].iloc[-1]),
            ("duplicate_timestamps", int(cleaned["timestamp"].duplicated().sum())),
            ("columns", ",".join(cleaned.columns))]
    for r, c in malformed["reason"].value_counts().items():
        rows.append((f"malformed:{r}", int(c)))
    for r, c in removed["reason"].value_counts().items():
        rows.append((f"removed:{r}", int(c)))
    return pd.DataFrame(rows, columns=["metric", "value"])

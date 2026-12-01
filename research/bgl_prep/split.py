"""Chronological split from timestamps only."""
import pandas as pd

FRACTIONS = (0.6, 0.2)  # train, validation; test = remainder


def _snap(ts: pd.Series, pos: int) -> int:
    """Move cut forward so equal timestamps are never split across sets."""
    n = len(ts)
    while 0 < pos < n and ts.iat[pos] == ts.iat[pos - 1]:
        pos += 1
    return pos


def split_bounds(ts: pd.Series) -> dict[str, tuple[int, int]]:
    """Half-open positions [start, end) per split over timestamp-sorted rows."""
    assert ts.is_monotonic_increasing, "timestamps must be sorted"
    n = len(ts)
    a = _snap(ts, int(n * FRACTIONS[0]))
    b = _snap(ts, int(n * (FRACTIONS[0] + FRACTIONS[1])))
    return {"train": (0, a), "validation": (a, b), "test": (b, n)}


def split_summary(ts: pd.Series, bounds: dict[str, tuple[int, int]]) -> pd.DataFrame:
    rows = []
    for name, (s, e) in bounds.items():
        rows.append({"split": name, "start_pos": s, "end_pos": e, "rows": e - s,
                     "fraction": (e - s) / len(ts),
                     "timestamp_min": ts.iat[s], "timestamp_max": ts.iat[e - 1]})
    return pd.DataFrame(rows)

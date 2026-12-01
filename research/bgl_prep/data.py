"""Section 1 inputs: only row_id, timestamp and message fields are loaded."""
import json

import numpy as np
import pandas as pd

from .pipeline import PROCESSED

SPLITS = ("train", "validation", "test")
INPUT_COLS = ["row_id", "timestamp", "content", "level", "component", "type"]


def load_bounds(path=PROCESSED / "split_indices.json") -> dict[str, tuple[int, int]]:
    cfg = json.loads(path.read_text())
    return {k: (cfg["splits"][k]["start"], cfg["splits"][k]["end"]) for k in SPLITS}


def split_column(n: int, bounds: dict[str, tuple[int, int]]) -> pd.Categorical:
    codes = np.empty(n, dtype="int8")
    for i, k in enumerate(SPLITS):
        s, e = bounds[k]
        codes[s:e] = i
    return pd.Categorical.from_codes(codes, categories=list(SPLITS))


def load_cleaned(path=PROCESSED / "bgl_cleaned.parquet") -> pd.DataFrame:
    df = pd.read_parquet(path, columns=INPUT_COLS)
    for c in ("level", "component", "type"):
        df[c] = df[c].astype(str)
    return df

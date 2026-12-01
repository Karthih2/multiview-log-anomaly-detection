"""BGL label distribution per split. Labels are read here, in evaluation/, and nowhere else.
Run from research/:  python -m evaluation.bgl_label_distribution"""
import pandas as pd

from bgl_prep.data import SPLITS, load_bounds
from bgl_prep.pipeline import PROCESSED, RAW, TABLES


def read_raw_labels(path=RAW) -> pd.Series:
    """First whitespace token of each raw line, indexed by 0-based raw line number (= row_id)."""
    toks = []
    with open(path, "r", encoding="utf-8", errors="replace", newline="\n") as f:
        for line in f:
            p = line.split(None, 1)
            toks.append(p[0] if p else "")
    return pd.Series(toks, name="label_raw")


def label_distribution(labels: pd.Series, row_ids: pd.Series, bounds: dict) -> pd.DataFrame:
    lab = labels.iloc[row_ids.to_numpy()].reset_index(drop=True)
    rows = []
    for name in SPLITS:
        s, e = bounds[name]
        part = lab.iloc[s:e]
        for v, c in part.value_counts().items():
            rows.append({"split": name, "label_raw": v, "is_anomaly": v != "-", "rows": int(c), "fraction": c / len(part)})
    return pd.DataFrame(rows)


def run() -> pd.DataFrame:
    ids = pd.read_parquet(PROCESSED / "bgl_cleaned.parquet", columns=["row_id"])["row_id"]
    out = label_distribution(read_raw_labels(), ids, load_bounds())
    out.to_csv(TABLES / "bgl_label_distribution.csv", index=False)
    return out


if __name__ == "__main__":
    run()

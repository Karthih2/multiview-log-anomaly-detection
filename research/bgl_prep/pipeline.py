"""Orchestrate: parse -> clean -> split -> write outputs."""
import json
from pathlib import Path

import pandas as pd

from .audit import data_audit
from .clean import clean
from .parse import parse_file
from .split import FRACTIONS, split_bounds, split_summary

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw/bgl/BGL.log"
PROCESSED = ROOT / "data/processed"
TABLES = ROOT / "results/tables"


def run(raw: Path = RAW, processed: Path = PROCESSED, tables: Path = TABLES) -> dict:
    processed.mkdir(parents=True, exist_ok=True)
    tables.mkdir(parents=True, exist_ok=True)
    parsed, malformed = parse_file(str(raw))
    n_raw = len(parsed) + len(malformed)
    cleaned, removed = clean(parsed)
    ts = cleaned["timestamp"]
    bounds = split_bounds(ts)
    summary = split_summary(ts, bounds)

    cleaned.to_parquet(processed / "bgl_cleaned.parquet", index=False)
    cfg = {"fractions": {"train": FRACTIONS[0], "validation": FRACTIONS[1],
                         "test": round(1 - sum(FRACTIONS), 10)},
           "order": "sorted by (timestamp, row_id); positions index bgl_cleaned.parquet rows",
           "n_rows": len(cleaned),
           "splits": {k: {"start": s, "end": e, "timestamp_min": str(ts.iat[s]),
                          "timestamp_max": str(ts.iat[e - 1])}
                      for k, (s, e) in bounds.items()}}
    (processed / "split_indices.json").write_text(json.dumps(cfg, indent=2))
    data_audit(n_raw, parsed, malformed, removed, cleaned).to_csv(tables / "bgl_data_audit.csv", index=False)
    summary.to_csv(tables / "bgl_split_summary.csv", index=False)
    bad = pd.concat([malformed, removed.assign(raw_line="")], ignore_index=True)
    mpath = tables / "bgl_malformed_rows.csv"
    if len(bad):
        bad.to_csv(mpath, index=False)
    elif mpath.exists():
        mpath.unlink()
    return cfg


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))

"""Fresh-process verification: reads only files on disk. Run: python -m bgl_prep.verify"""
import json
import sys

import pandas as pd
import pyarrow.parquet as pq

from .pipeline import PROCESSED, RAW, TABLES

EXPECTED_COLS = ["row_id", "unix_ts", "date", "node", "node_repeat", "type",
                 "component", "level", "content", "timestamp"]


def main() -> int:
    errs: list[str] = []

    def check(ok: bool, msg: str) -> None:
        print(("PASS " if ok else "FAIL ") + msg)
        if not ok:
            errs.append(msg)

    schema = pq.read_schema(PROCESSED / "bgl_cleaned.parquet")
    check(schema.names == EXPECTED_COLS, f"schema columns {schema.names}")
    df = pd.read_parquet(PROCESSED / "bgl_cleaned.parquet")
    cfg = json.loads((PROCESSED / "split_indices.json").read_text())
    audit = pd.read_csv(TABLES / "bgl_data_audit.csv").set_index("metric")["value"]
    summ = pd.read_csv(TABLES / "bgl_split_summary.csv", parse_dates=["timestamp_min", "timestamp_max"])

    n = len(df)
    check(str(df["timestamp"].dtype).startswith("datetime64"), "timestamp dtype datetime64")
    check(df["timestamp"].notna().all(), "no null timestamps")
    check(df["content"].str.strip().ne("").all() and df["node"].notna().all(), "no empty content/node")
    key = df[["timestamp", "row_id"]]
    check(df["timestamp"].is_monotonic_increasing, "timestamps non-decreasing")
    check(key.sort_values(["timestamp", "row_id"]).index.equals(key.index), "order == (timestamp,row_id)")
    check(df["row_id"].is_unique, "row_id unique")

    check(int(audit["cleaned_rows"]) == n == cfg["n_rows"], f"row count {n} matches audit+json")
    with open(RAW, "rb") as f:
        raw_lines = sum(chunk.count(b"\n") for chunk in iter(lambda: f.read(1 << 24), b""))
    check(raw_lines == int(audit["raw_lines"]), f"raw line count {raw_lines} == audit")
    removed_total = int(audit["malformed_rows"]) + int(audit["removed_after_parse"])
    check(raw_lines - removed_total == n, "raw - removed == cleaned")
    bad_path = TABLES / "bgl_malformed_rows.csv"
    check(bad_path.exists() == (removed_total > 0), "malformed csv present iff rows removed")
    if bad_path.exists():
        check(len(pd.read_csv(bad_path, usecols=["row_id"])) == removed_total, "malformed csv rows == removed")

    sp = cfg["splits"]
    order = ["train", "validation", "test"]
    spans = [(sp[k]["start"], sp[k]["end"]) for k in order]
    check(spans[0][0] == 0 and spans[-1][1] == n, "splits cover [0, n)")
    check(all(spans[i][1] == spans[i + 1][0] for i in range(2)), "splits contiguous, no overlap")
    ids = [set(df["row_id"].iloc[s:e]) for s, e in spans]
    check(not (ids[0] & ids[1] or ids[0] & ids[2] or ids[1] & ids[2]), "row_id sets disjoint")
    check(sum(len(i) for i in ids) == n, "split sizes sum to n")
    for i, k in enumerate(order):
        s, e = spans[i]
        check(str(df["timestamp"].iat[s]) == sp[k]["timestamp_min"]
              and str(df["timestamp"].iat[e - 1]) == sp[k]["timestamp_max"], f"{k} boundaries match json")
        r = summ.set_index("split").loc[k]
        check(int(r["rows"]) == e - s and r["timestamp_min"] == df["timestamp"].iat[s]
              and r["timestamp_max"] == df["timestamp"].iat[e - 1], f"{k} summary csv matches")
    for i in range(2):
        check(df["timestamp"].iat[spans[i][1] - 1] < df["timestamp"].iat[spans[i + 1][0]],
              f"{order[i]} max < {order[i + 1]} min (strict)")
    fr = [(e - s) / n for s, e in spans]
    check(abs(fr[0] - .6) < 1e-3 and abs(fr[1] - .2) < 1e-3 and abs(fr[2] - .2) < 1e-3,
          f"fractions ~60/20/20 {[round(x, 6) for x in fr]}")
    print("RESULT:", "FAILED" if errs else "ALL PASSED")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())

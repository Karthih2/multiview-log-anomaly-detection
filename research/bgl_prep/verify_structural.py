"""Fresh-process disk verification. Run: python -m bgl_prep.verify_structural [--deep]"""
import hashlib
import sys

import joblib
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from . import structural
from .data import SPLITS, load_bounds
from .pipeline import PROCESSED, TABLES

OUT = ["bgl_parsed", "bgl_structural_features", "bgl_structural_raw_scores"]
TABLE_FILES = ["bgl_parser_audit", "bgl_parser_evaluation_status", "bgl_template_summary",
               "bgl_structural_feature_summary", "bgl_structural_model_summary", "bgl_unseen_template_summary"]


def main(deep: bool) -> int:
    errs: list[str] = []

    def check(ok, msg):
        print(("PASS " if ok else "FAIL ") + msg)
        if not ok:
            errs.append(msg)

    cleaned = pd.read_parquet(PROCESSED / "bgl_cleaned.parquet", columns=["row_id", "timestamp", "content"])
    bounds = load_bounds()
    n = len(cleaned)
    parsed = pd.read_parquet(PROCESSED / "bgl_parsed.parquet")
    feats = pd.read_parquet(PROCESSED / "bgl_structural_features.parquet")
    scores = pd.read_parquet(PROCESSED / "bgl_structural_raw_scores.parquet")
    models = joblib.load(  # trusted: artifact produced locally by structural_run, never from outside
PROCESSED / "bgl_structural_models.joblib")

    check(len(parsed) == len(feats) == len(scores) == n, f"row counts equal Section 1 ({n})")
    for f in OUT:
        names = pq.read_schema(PROCESSED / f"{f}.parquet").names
        check(not any("label" in c or "anomal" in c for c in names), f"{f}: no label columns")
    check(parsed["row_id"].equals(cleaned["row_id"]) and parsed["timestamp"].equals(cleaned["timestamp"]),
          "parsed row_id/timestamp identical to Section 1 order")
    check(parsed["timestamp"].is_monotonic_increasing, "parsed chronological order")
    check(parsed["content"].astype(str).equals(cleaned["content"].astype(str)), "message content preserved")
    exp_split = np.empty(n, dtype=object)
    for k in SPLITS:
        exp_split[bounds[k][0]:bounds[k][1]] = k
    check((parsed["split"].astype(str).to_numpy() == exp_split).all(), "split column matches split_indices.json")
    check(parsed["template_id"].notna().all() and parsed["template"].str.len().gt(0).all(), "template ids/text non-null")
    pc = parsed["param_count"]
    check((pc == parsed["params"].map(len)).all() and pc.min() >= 0, "param_count == len(params) >= 0")
    check((pc == parsed["template"].str.count(r"<\*>")).all(), "param_count == wildcard count in template")
    first = parsed.drop_duplicates("template_id")["template_id"].to_numpy()
    check((np.diff(first) > 0).all(), "template ids first appear in ascending order (online parse)")

    for name, df in (("features", feats), ("scores", scores)):
        check(df["row_id"].equals(parsed["row_id"]) and df["split"].astype(str).equals(parsed["split"].astype(str)),
              f"{name} rows match parsed rows")
    check(feats["template_id"].equals(parsed["template_id"]) and feats["param_count"].equals(parsed["param_count"]),
          "features template_id/param_count match parsed")
    train = parsed["split"].astype(str) == "train"
    tc = parsed.loc[train, "template_id"].value_counts()
    exp_cnt = parsed["template_id"].map(tc).fillna(0).astype("int64")
    check((feats["train_template_count"] == exp_cnt).all(), "train_template_count recomputed from train rows only")
    check(abs(feats["train_template_freq"] - exp_cnt / train.sum()).max() < 1e-12, "train_template_freq correct")
    notrain = ~parsed["template_id"].isin(tc.index)
    check((feats.loc[notrain, "train_template_count"] == 0).all() and feats.loc[notrain, "unseen_template"].all(),
          "freq == 0 and unseen for templates absent from train")
    check((feats["unseen_template"] == (exp_cnt == 0)).all() and not feats.loc[train, "unseen_template"].any(),
          "unseen indicator exact; no train row unseen")
    for c in structural.CAT:
        check((feats[c].astype(str) == parsed[c].astype(str)).all(), f"feature {c} matches parsed")
    s = scores[["iforest_score_samples", "lof_score_samples"]]
    check(np.isfinite(s.to_numpy()).all(), "raw scores finite")

    m = models["meta"]
    th = hashlib.sha256(parsed.loc[train, "row_id"].to_numpy("int64").tobytes()).hexdigest()
    check(m["fit_split"] == "train" and m["n_fit_rows"] == bounds["train"][1] and m["train_row_id_sha256"] == th,
          "model meta: fitted on exactly the train rows")
    check(m["train_row_id_max"] == int(parsed.loc[train, "row_id"].max()), "fit row_id max within train")
    check(m["train_template_ids"] == sorted(map(int, tc.index)), "model train template ids == train templates")
    pre = models["preprocessor"]
    cats = pre.named_transformers_["cat"].categories_
    for c, cat in zip(structural.CAT, cats):
        tr_vals = set(parsed.loc[train, c].astype(str))
        check(set(cat) == tr_vals, f"encoder categories for {c} == train values")
    ftr = feats.loc[train]
    sc = pre.named_transformers_["num"]
    check(np.allclose(sc.mean_, ftr[structural.NUM].mean().to_numpy()), "scaler mean == train mean")
    check(m["n_lof_fit_rows"] == len(ftr.drop_duplicates(subset=structural.FEATURE_COLS)), "LOF fit rows == unique train vectors")
    ev = pd.read_csv(TABLES / "bgl_parser_evaluation_status.csv").set_index("metric")["value"]
    check(ev["status"] == "unavailable", "parser evaluation status = unavailable")
    check(all((TABLES / f"{t}.csv").exists() for t in TABLE_FILES), "all 6 tables present")
    check(not list(TABLES.glob("*.md")), "no markdown result files")

    if deep:
        from .drain import parse_messages
        k = 300_000
        ids = parse_messages(cleaned["content"].iloc[:k].tolist())[0]
        check(ids == parsed["template_id"].iloc[:k].tolist(), f"independent Drain re-parse of first {k} rows matches")
        f2 = structural.build_features(parsed.assign(level=parsed["level"].astype(str)))
        m2 = structural.fit_models(f2)
        s2 = structural.score(m2, f2)
        for c in ("iforest_score_samples", "lof_score_samples"):
            check(np.allclose(s2[c], scores[c], rtol=0, atol=1e-12), f"{c}: full refit reproduces all saved scores")
    print("RESULT:", "FAILED" if errs else "ALL PASSED")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main("--deep" in sys.argv))

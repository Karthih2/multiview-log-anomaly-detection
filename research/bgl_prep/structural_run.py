"""Stage B: structural features + IF/LOF raw scores from bgl_parsed.parquet on disk."""
import joblib
import pandas as pd

from .data import SPLITS
from .pipeline import PROCESSED, TABLES
from .structural import FEATURE_COLS, build_features, fit_models, score

PARSED_COLS = ["row_id", "split", "template_id", "param_count", "level", "component", "type"]


def feature_summary(feats: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for s in SPLITS:
        sub = feats[feats["split"] == s]
        for c in ["train_template_count", "train_template_freq", "unseen_template", "param_count"]:
            rows.append((s, c, "mean", float(sub[c].mean())))
            rows.append((s, c, "max", float(sub[c].max())))
        for c in ["level", "component", "type", "template_id"]:
            rows.append((s, c, "n_unique", int(sub[c].nunique())))
    return pd.DataFrame(rows, columns=["split", "feature", "stat", "value"])


def unseen_summary(feats: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for s in SPLITS:
        sub = feats[feats["split"] == s]
        u = sub[sub["unseen_template"]]
        rows.append({"split": s, "rows": len(sub), "unseen_rows": len(u),
                     "unseen_row_rate": len(u) / len(sub),
                     "templates": int(sub["template_id"].nunique()),
                     "unseen_templates": int(u["template_id"].nunique())})
    return pd.DataFrame(rows)


def model_summary(models: dict, scores: pd.DataFrame) -> pd.DataFrame:
    m = models["meta"]
    rows = []
    for name, col, params, fit_rows in [
            ("IsolationForest", "iforest_score_samples", m["if_params"], m["n_fit_rows"]),
            ("LocalOutlierFactor", "lof_score_samples", m["lof_params"], m["n_lof_fit_rows"])]:
        for s in SPLITS:
            x = scores.loc[scores["split"] == s, col]
            rows.append({"model": name, "split": s, "score_column": col,
                         "score_direction": "higher=more normal (raw sklearn score_samples)",
                         "params": str(params), "fit_split": "train", "fit_rows": fit_rows,
                         "n_features": len(m["feature_cols"]), "rows": len(x),
                         "score_min": x.min(), "score_mean": x.mean(), "score_max": x.max(), "score_std": x.std()})
    return pd.DataFrame(rows)


def run() -> dict:
    parsed = pd.read_parquet(PROCESSED / "bgl_parsed.parquet", columns=PARSED_COLS)
    feats = build_features(parsed)
    del parsed
    models = fit_models(feats)
    scores = score(models, feats)
    feats.to_parquet(PROCESSED / "bgl_structural_features.parquet", index=False)
    scores.to_parquet(PROCESSED / "bgl_structural_raw_scores.parquet", index=False)
    joblib.dump(models, PROCESSED / "bgl_structural_models.joblib", compress=3)
    feature_summary(feats).to_csv(TABLES / "bgl_structural_feature_summary.csv", index=False)
    unseen_summary(feats).to_csv(TABLES / "bgl_unseen_template_summary.csv", index=False)
    model_summary(models, scores).to_csv(TABLES / "bgl_structural_model_summary.csv", index=False)
    return models


if __name__ == "__main__":
    run()

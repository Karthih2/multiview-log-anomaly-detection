"""Structural features and baselines. Everything learned is fit on the train split only."""
import hashlib

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import IsolationForest
from sklearn.neighbors import LocalOutlierFactor
from sklearn.preprocessing import OneHotEncoder, StandardScaler

NUM = ["log1p_train_count", "param_count"]
BIN = ["unseen_template"]
CAT = ["level", "component", "type"]
FEATURE_COLS = NUM + BIN + CAT
SEED = 42
IF_PARAMS = {"n_estimators": 100, "max_samples": 256, "random_state": SEED, "n_jobs": -1}
LOF_PARAMS = {"n_neighbors": 20, "novelty": True}


def build_features(parsed: pd.DataFrame) -> pd.DataFrame:
    """parsed needs row_id, split, template_id, param_count, level, component, type."""
    train_counts = parsed.loc[parsed["split"] == "train", "template_id"].value_counts()
    cnt = parsed["template_id"].map(train_counts).fillna(0).astype("int64")
    n_train = int(train_counts.sum())
    return pd.DataFrame({
        "row_id": parsed["row_id"].to_numpy(),
        "split": parsed["split"].to_numpy(),
        "template_id": parsed["template_id"].to_numpy(),
        "train_template_count": cnt.to_numpy(),
        "train_template_freq": (cnt / n_train).to_numpy(),
        "log1p_train_count": np.log1p(cnt).to_numpy(),
        "unseen_template": (cnt == 0).to_numpy(),
        "param_count": parsed["param_count"].to_numpy(),
        "level": parsed["level"].to_numpy(),
        "component": parsed["component"].to_numpy(),
        "type": parsed["type"].to_numpy(),
    })


def make_preprocessor() -> ColumnTransformer:
    return ColumnTransformer([
        ("num", StandardScaler(), NUM),
        ("bin", "passthrough", BIN),
        ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CAT)])


def _matrix(pre: ColumnTransformer, df: pd.DataFrame) -> np.ndarray:
    d = df[FEATURE_COLS].copy()
    d["unseen_template"] = d["unseen_template"].astype("int8")
    return pre.transform(d).astype("float32")


def fit_models(feats: pd.DataFrame) -> dict:
    train = feats[feats["split"] == "train"]
    d = train[FEATURE_COLS].copy()
    d["unseen_template"] = d["unseen_template"].astype("int8")
    pre = make_preprocessor().fit(d)
    iforest = IsolationForest(**IF_PARAMS).fit(_matrix(pre, train))
    uniq = train.drop_duplicates(subset=FEATURE_COLS)
    lof = LocalOutlierFactor(**{**LOF_PARAMS, "n_neighbors": min(LOF_PARAMS["n_neighbors"], len(uniq) - 1)})
    lof.fit(_matrix(pre, uniq))
    meta = {"fit_split": "train", "n_fit_rows": len(train), "n_lof_fit_rows": len(uniq),
            "train_row_id_sha256": hashlib.sha256(train["row_id"].to_numpy("int64").tobytes()).hexdigest(),
            "train_row_id_max": int(train["row_id"].max()),
            "train_template_ids": sorted(map(int, train["template_id"].unique())),
            "if_params": IF_PARAMS, "lof_params": {**LOF_PARAMS, "n_neighbors": lof.n_neighbors},
            "lof_fit_on": "unique train feature vectors", "feature_cols": FEATURE_COLS}
    return {"preprocessor": pre, "iforest": iforest, "lof": lof, "meta": meta}


def score(models: dict, feats: pd.DataFrame) -> pd.DataFrame:
    """Raw sklearn score_samples (higher = more normal). Computed per unique feature vector."""
    gid = feats.groupby(FEATURE_COLS, sort=False, observed=True).ngroup().to_numpy()
    first = np.unique(gid, return_index=True)[1]  # row i of reps == group i
    X = _matrix(models["preprocessor"], feats.iloc[first])
    s_if = models["iforest"].score_samples(X)
    s_lof = models["lof"].score_samples(X)
    return pd.DataFrame({"row_id": feats["row_id"].to_numpy(), "split": feats["split"].to_numpy(),
                         "iforest_score_samples": s_if[gid], "lof_score_samples": s_lof[gid]})

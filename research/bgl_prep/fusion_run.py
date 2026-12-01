"""Stage E: calibrate, fuse, threshold. Reads Section 2/3 outputs; never rewrites them."""
import joblib
import numpy as np
import pandas as pd

from . import calibrate
from .data import SPLITS, load_bounds
from .fusion import METHODS, VIEWS, compute_all
from .pipeline import PROCESSED, TABLES
from .threshold import K, MIN_PERIODS, MIN_SCALE, WINDOW


def rd(name: str, cols: list[str]) -> pd.DataFrame:
    return pd.read_parquet(PROCESSED / f"{name}.parquet", columns=cols)


def load_inputs() -> pd.DataFrame:
    st = rd("bgl_structural_raw_scores", ["row_id", "split", "iforest_score_samples", "lof_score_samples"])
    se = rd("bgl_semantic_raw_scores", ["row_id", "split", "semantic_dist", "nearest_prototype"])
    tm = rd("bgl_temporal_raw_scores", ["row_id", "split", "freq_baseline_score", "bigram_surprise", "hmm_surprise"])
    sf = rd("bgl_structural_features", ["row_id", "split", "train_template_count"])
    tf = rd("bgl_temporal_features", ["row_id", "split", "inter_arrival_s"])
    for d in (se, tm, sf, tf):
        assert (d["row_id"].to_numpy() == st["row_id"].to_numpy()).all(), "row_id misaligned"
        assert (d["split"].astype(str).to_numpy() == st["split"].astype(str).to_numpy()).all(), "split misaligned"
    return pd.DataFrame({
        "row_id": st["row_id"].to_numpy(), "split": st["split"].astype(str).to_numpy(),
        "structural_if": st["iforest_score_samples"].to_numpy(), "structural_lof": st["lof_score_samples"].to_numpy(),
        "semantic_dist": se["semantic_dist"].to_numpy(), "nearest_prototype": se["nearest_prototype"].to_numpy().astype("int64"),
        "temporal_freq": tm["freq_baseline_score"].to_numpy(), "temporal_bigram": tm["bigram_surprise"].to_numpy(),
        "temporal_hmm": tm["hmm_surprise"].to_numpy(),
        "train_template_count": sf["train_template_count"].to_numpy(), "inter_arrival_s": tf["inter_arrival_s"].to_numpy()})


def stat_rows(df: pd.DataFrame, split: pd.Series, key: str) -> list[dict]:
    rows = []
    for c in df.columns:
        for s in SPLITS:
            x = df.loc[(split == s).to_numpy(), c]
            rows.append({key: c, "split": s, "rows": len(x), "mean": x.mean(), "median": x.median(),
                         "p99": x.quantile(.99), "min": x.min(), "max": x.max(), "n_nonfinite": int((~np.isfinite(x)).sum())})
    return rows


def run() -> dict:
    inp = load_inputs()
    train_end = load_bounds()["train"][1]
    out = compute_all(inp, train_end)
    ids = {"row_id": inp["row_id"].to_numpy(), "split": inp["split"].to_numpy()}
    for name, key in (("calibrated", "bgl_calibrated_view_scores"), ("fusion", "bgl_fusion_scores"),
                      ("weights", "bgl_fusion_weights"), ("thresholds", "bgl_threshold_outputs")):
        pd.concat([pd.DataFrame(ids), out[name]], axis=1).to_parquet(PROCESSED / f"{key}.parquet", index=False)
    art = out["artifacts"]
    art["meta"] = {"fit_split": "train", "n_fit_rows": train_end, "methods": list(METHODS),
                   "threshold_params": {"window": WINDOW, "k": K, "min_periods": MIN_PERIODS, "min_scale": MIN_SCALE}}
    joblib.dump(art, PROCESSED / "bgl_fusion_calibration.joblib", compress=3)

    split = inp["split"]
    cal_rows = []
    for name, m in art["calibration"].items():
        cal = out["calibrated"][name]
        cal_rows.append({"score": name, "source_column": m["source_column"], "raw_higher_is_anomalous": m["higher_is_anomalous_raw"],
                         "flipped_to_anomalous_high": m["flipped"], "method": m["method"], "train_rows": m["n_train"],
                         "train_unique_values": m["n_unique"], "oriented_train_min": m["min"], "oriented_train_median": m["median"],
                         "oriented_train_max": m["max"],
                         **{f"mean_cal_{s}": float(cal[(split == s).to_numpy()].mean()) for s in SPLITS},
                         **{f"frac_saturated_{s}": float((cal[(split == s).to_numpy()] >= 1.0).mean()) for s in SPLITS}})
    pd.DataFrame(cal_rows).to_csv(TABLES / "bgl_score_calibration_summary.csv", index=False)

    fus = out["fusion"]
    desc = {"structural": "view: mean(IF, LOF) calibrated", "semantic": "view: calibrated prototype distance",
            "temporal": "view: mean(freq, bigram, HMM) calibrated", "equal": "mean of 3 views (1/3 each)",
            "rank": "train-ECDF of view scores, mean, train-ECDF again", "reliability": "reliability-weighted mean of 3 views"}
    fr = pd.DataFrame(stat_rows(fus, split, "method"))
    fr.insert(1, "description", fr["method"].map(desc))
    fr.to_csv(TABLES / "bgl_fusion_summary.csv", index=False)
    w = out["weights"]
    pd.DataFrame(stat_rows(w, split, "column")).to_csv(TABLES / "bgl_fusion_weight_summary.csv", index=False)

    th = out["thresholds"]
    rows = []
    for m in METHODS:
        for s in SPLITS:
            msk = (split == s).to_numpy()
            thr, flag = th[f"{m}_threshold"][msk], th[f"{m}_flag"][msk]
            rows.append({"method": m, "split": s, "rows": int(msk.sum()), "valid_threshold_rows": int(thr.notna().sum()),
                         "flagged_rows": int(flag.sum()), "flag_rate": float(flag.mean()), "threshold_mean": float(thr.mean()),
                         "threshold_min": float(thr.min()), "threshold_max": float(thr.max()),
                         "window": WINDOW, "k": K, "min_periods": MIN_PERIODS, "min_scale": MIN_SCALE,
                         "rule": "median+k*max(1.4826*MAD,min_scale) over previous rows only"})
    pd.DataFrame(rows).to_csv(TABLES / "bgl_threshold_summary.csv", index=False)
    return out


if __name__ == "__main__":
    run()

"""Writes results/audit/root_cause.json: why the retired v1 run has test AUC-ROC < 0.5 (reads v1 outputs + labels)."""
import json
import numpy as np
from sklearn.metrics import roc_auc_score
from bgl_prep.data import load_bounds
from evaluation.bgl_data import load_labels, load_scores

s, rid, tid = load_scores(); y = load_labels(rid); b = load_bounds()
tr = np.isin(tid, np.unique(tid[:b["train"][1]]))
auc = {k: {m: round(float(roc_auc_score(y[a:e], s[m].to_numpy()[a:e])), 4) for m in ("view_structural", "view_semantic", "view_temporal", "reliability")}
       for k, (a, e) in b.items()}
a, e = b["test"]
big = np.bincount(tid[a:e][~tr[a:e]]).argmax()
out = {"finding": "no inverted score; higher = more anomalous everywhere (train AUC of structural view is above 0.5)",
       "roc_auc_by_split": auc,
       "anomaly_rate_by_split": {k: round(float(y[a:e].mean()), 4) for k, (a, e) in b.items()},
       "test_rows_with_template_unseen_in_training": round(float((~tr[a:e]).mean()), 4),
       "test_anomaly_rate_unseen_vs_seen": [round(float(y[a:e][~tr[a:e]].mean()), 4), round(float(y[a:e][tr[a:e]].mean()), 4)],
       "largest_unseen_test_template_rows_and_anomaly_rate": [int((tid[a:e] == big).sum()), round(float(y[a:e][tid[a:e] == big].mean()), 4)],
       "root_cause": "distribution shift plus saturated calibration: most test rows carry templates unseen in the learning window, and a few huge "
                     "bursts of such templates are labelled normal; they score at the calibration maximum, above the labelled anomalies, "
                     "so ranking among unseen rows is lost",
       "fix": "not a sign flip (that would be selecting on test). v2 scores each line's own text, normalises with learning-window ranges only, "
              "and reports seen/unseen results separately; the label shift is reported as a limitation"}
(open("results/audit/root_cause.json", "w")).write(json.dumps(out, indent=2))
print(json.dumps(out, indent=1))

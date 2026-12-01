"""Parity check: the app's pipeline stages and research/logsight_run.py give identical scores on one 50k sample.

    python scripts/parity_check.py [sample.log]      # default: first BGL sample in data/samples/bgl/

Runs each side in its own process (no code is imported across the two projects), writes both score
matrices to a temp folder, and compares them. Needs torch (SBERT). Exit code 0 = identical.
Output: results/audit/parity_check.json
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
APP = HERE.parent / "application"
APP_SIDE = r'''
import sys, numpy as np
sys.path.insert(0, ".")
from pathlib import Path
from app.core.pipeline_config import load_pipeline_config
from app.pipeline import stages
from app.pipeline.result import ViewScores
cfg = load_pipeline_config()
df, _ = stages.ingest(Path(sys.argv[1]))
df = stages.parse(df)
tr, _ = stages.split(df, cfg)
emb, structural, temporal = stages.build_features(df, tr, cfg)
sem, km = stages.score_semantic(emb, tr, cfg)
st, *_ = stages.score_structural(structural, tr, cfg)
tp, _ = stages.score_temporal(df, temporal, tr, cfg)
final, _ = stages.fuse(ViewScores(semantic=sem, structural=st, temporal=tp), emb, km, structural, temporal, cfg, tr)
np.save(sys.argv[2], np.stack([sem, st, tp, final], axis=1))
'''


def py(root: Path) -> str:
    return str(root / ".venv" / "Scripts" / "python.exe")


def main() -> int:
    sample = Path(sys.argv[1]) if len(sys.argv) > 1 else sorted((HERE / "data/samples/bgl").glob("*.log"))[0]
    tmp = Path(tempfile.mkdtemp())
    subprocess.check_call([py(APP), "-c", APP_SIDE, str(sample.resolve()), str(tmp / "app.npy")], cwd=APP / "backend",
                          env={**__import__("os").environ, "PYTHONPATH": str(APP)})
    subprocess.check_call([py(HERE), "logsight_run.py", "--sample", str(sample), "--out", str(tmp)], cwd=HERE)
    a, r = np.load(tmp / "app.npy"), np.load(tmp / "scores.npy")  # columns: semantic, structural, temporal, final
    diff = float(np.abs(a - r).max())
    out = {"sample": sample.name, "rows": int(len(a)), "max_abs_diff": diff, "identical": bool(np.array_equal(a, r))}
    (HERE / "results/audit").mkdir(parents=True, exist_ok=True)
    (HERE / "results/audit/parity_check.json").write_text(json.dumps(out, indent=2))
    print(out)
    return 0 if out["identical"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

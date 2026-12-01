"""The pinned engine copy in research/ must equal application/engine/ byte for byte.

Score-level parity on a 50k sample needs torch: run `python scripts/parity_check.py`.
"""
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _hashes(base: Path) -> dict[str, str]:
    return {p.relative_to(base).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(base.rglob("*.py"))}


def test_engine_copy_is_identical():
    assert _hashes(ROOT / "research/logsight_engine") == _hashes(ROOT / "application/engine")


def test_min_max_uses_learning_window_only():
    import numpy as np
    from logsight_run import _min_max
    v = np.array([0.0, 1.0, 2.0, 100.0])
    assert abs(_min_max(v, 3)[2] - 1.0) < 1e-6
    assert _min_max(v, 3)[3] > 1  # a later, larger value is not squashed into [0, 1]


def test_structural_score_range_from_fit_rows():
    import numpy as np
    from logsight_engine.detection.structural_scoring import structural_anomaly_score

    class M:  # stand-in detector: decision_function = -x[:, 0]
        def decision_function(self, X):
            return -X[:, 0]
    X = np.array([[0.0], [1.0], [2.0], [50.0]])
    s = structural_anomaly_score(X, M(), M(), fit_rows=3)
    assert s[3] > 1 and abs(s[2] - 1.0) < 1e-6

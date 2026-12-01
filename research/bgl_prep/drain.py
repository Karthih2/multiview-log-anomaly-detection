"""Chronological Drain3 parsing from message text only."""
from collections.abc import Sequence

import pandas as pd
from drain3 import TemplateMiner
from drain3.template_miner_config import TemplateMinerConfig

WILDCARD = "<*>"
DRAIN_CONFIG = {"drain_depth": 4, "drain_sim_th": 0.5, "drain_max_children": 100,
                "drain_max_clusters": None, "profiling_enabled": False}


def make_miner(config: dict | None = None) -> TemplateMiner:
    cfg = TemplateMinerConfig()
    for k, v in (config or DRAIN_CONFIG).items():
        setattr(cfg, k, v)
    cfg.snapshot_interval_minutes = 0
    return TemplateMiner(config=cfg)


def extract_params(template_tokens: Sequence[str], content_tokens: Sequence[str]) -> list[str] | None:
    """Wildcard-aligned tokens; None when token counts disagree."""
    if len(template_tokens) != len(content_tokens):
        return None
    return [c for t, c in zip(template_tokens, content_tokens) if t == WILDCARD]


def parse_messages(contents: Sequence[str], config: dict | None = None):
    """Feed messages in the given order. Returns (ids, templates, params, misaligned_count)."""
    miner = make_miner(config)
    tmpl: dict[int, str] = {}
    toks: dict[int, list[str]] = {}
    ids, templates, params, bad = [], [], [], 0
    for msg in contents:
        r = miner.add_log_message(msg)
        cid = r["cluster_id"]
        if r["change_type"] != "none" or cid not in tmpl:
            tmpl[cid] = r["template_mined"]
            toks[cid] = tmpl[cid].split()
        p = extract_params(toks[cid], msg.split())
        if p is None:
            bad += 1
            p = []
        ids.append(cid)
        templates.append(tmpl[cid])
        params.append(p)
    return ids, templates, params, bad


def parse_frame(df: pd.DataFrame, config: dict | None = None) -> tuple[pd.DataFrame, int]:
    """df must be timestamp-sorted with a content column. Returns (parsed frame, misaligned)."""
    assert df["timestamp"].is_monotonic_increasing, "parse in chronological order only"
    ids, templates, params, bad = parse_messages(df["content"].tolist(), config)
    out = df.copy()
    out["template_id"] = pd.array(ids, dtype="int32")
    out["template"] = templates
    out["params"] = params
    out["param_count"] = pd.array([len(p) for p in params], dtype="int16")
    return out, bad

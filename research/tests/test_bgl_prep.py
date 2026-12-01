import inspect
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bgl_prep.clean import clean  # noqa: E402
from bgl_prep.parse import parse_chunk, split_line  # noqa: E402
from bgl_prep.split import split_bounds  # noqa: E402


def line(sec: int, label="-", msg="hello world", node="N1"):
    t = f"2005-06-03-15.42.{sec:02d}.100000"
    return f"{label} 1117838570 2005.06.03 {node} {t} {node} RAS KERNEL INFO {msg}"


def test_parse_valid_and_message_preserved():
    parts, reason = split_line(line(1))
    assert reason is None and len(parts) == 10 and parts[-1] == "hello world"


@pytest.mark.parametrize("raw,reason", [
    ("", "blank_line"), ("a b c", "too_few_fields"),
    ("- 1 2005.06.03 N t N RAS KERNEL INFO", "empty_message")])
def test_parse_malformed_reasons(raw, reason):
    assert split_line(raw)[1] == reason


def test_parse_drops_first_field_everywhere():
    df, bad = parse_chunk([line(1, label="SECRETTAG"), "SECRETTAG junk"], 0)
    assert "label_raw" not in df.columns and "SECRETTAG" not in df.to_csv()
    assert bad["raw_line"].tolist() == ["junk"]  # malformed output omits field 0 too


def test_parse_chunk_row_ids():
    df, bad = parse_chunk([line(1), "junk", line(2)], 10)
    assert df["row_id"].tolist() == [10, 12] and bad["row_id"].tolist() == [11]


def test_clean_drops_only_unusable_and_sorts():
    lines = [
        line(30),
        line(5),
        line(7, msg="x") + "",
        "- 1117838570 2005.06.03 N1 BADTIME N1 RAS KERNEL INFO x",
        "- notanint 2005.06.03 N1 2005-06-03-15.42.01.000000 N1 RAS KERNEL INFO x",
        line(10, node="N2"),
    ]
    df, _ = parse_chunk(lines, 0)
    out, removed = clean(df)
    assert out["timestamp"].is_monotonic_increasing
    assert out["row_id"].tolist() == [1, 2, 5, 0]
    assert dict(zip(removed["row_id"], removed["reason"])) == {
        3: "bad_timestamp", 4: "bad_unix_ts"}


def test_clean_rejects_out_of_range_year():
    bad = "- 1 2005.06.03 N1 1999-06-03-15.42.01.000000 N1 RAS KERNEL INFO x"
    out, removed = clean(parse_chunk([bad, line(1)], 0)[0])
    assert removed["reason"].tolist() == ["timestamp_out_of_range"] and len(out) == 1


def test_clean_stable_tie_order():
    df, _ = parse_chunk([line(5, msg="a"), line(5, msg="b")], 0)
    assert clean(df)[0]["row_id"].tolist() == [0, 1]


def _ts(n, ties=False):
    base = pd.Timestamp("2005-06-01")
    return pd.Series([base + pd.Timedelta(seconds=i // 3 if ties else i) for i in range(n)])


def test_split_boundaries_and_non_overlap():
    ts = _ts(100)
    assert split_bounds(ts) == {"train": (0, 60), "validation": (60, 80), "test": (80, 100)}


def test_split_ties_never_straddle():
    ts = _ts(100, ties=True)
    spans = list(split_bounds(ts).values())
    assert spans[0][0] == 0 and spans[-1][1] == 100
    assert all(spans[i][1] == spans[i + 1][0] for i in range(2))
    for (_, e1), (s2, _) in zip(spans, spans[1:]):
        assert ts.iloc[e1 - 1] < ts.iloc[s2]


def test_split_rejects_unsorted():
    with pytest.raises(AssertionError):
        split_bounds(_ts(10).iloc[::-1].reset_index(drop=True))


def test_split_does_not_take_labels():
    assert list(inspect.signature(split_bounds).parameters) == ["ts"]

"""Safe BGL line parsing. Raw file is only read, never written."""
from collections.abc import Iterable, Iterator

import pandas as pd

COLUMNS = ["unix_ts", "date", "node", "time", "node_repeat", "type", "component", "level", "content"]
TIME_FORMAT = "%Y-%m-%d-%H.%M.%S.%f"


def split_line(line: str) -> tuple[list[str] | None, str | None]:
    """Return (10 whitespace fields, None) or (None, malformed reason)."""
    parts = line.split(None, 9)
    if not parts:
        return None, "blank_line"
    if len(parts) == 9:
        return None, "empty_message"
    if len(parts) < 9:
        return None, "too_few_fields"
    return parts, None


def parse_chunk(lines: Iterable[str], first_row_id: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Parse into (valid rows, malformed rows). Field 0 of each line is skipped, never stored.
    row_id = 0-based raw line number."""
    rows, ids, bad = [], [], []
    for i, line in enumerate(lines, first_row_id):
        line = line.rstrip("\r\n")
        parts, reason = split_line(line)
        if parts is None:
            rest = line.split(None, 1)
            bad.append((i, reason, rest[1][:500] if len(rest) > 1 else ""))
        else:
            rows.append(parts[1:])
            ids.append(i)
    df = pd.DataFrame(rows, columns=COLUMNS)
    df.insert(0, "row_id", pd.array(ids, dtype="int64"))
    malformed = pd.DataFrame(bad, columns=["row_id", "reason", "raw_line"])
    return df, malformed


def read_chunks(path: str, chunk_lines: int = 500_000) -> Iterator[tuple[list[str], int]]:
    """Yield (lines, first_row_id). errors='replace' keeps undecodable bytes from crashing."""
    with open(path, "r", encoding="utf-8", errors="replace", newline="\n") as f:
        start = 0
        while True:
            lines = [ln for _, ln in zip(range(chunk_lines), f)]
            if not lines:
                return
            yield lines, start
            start += len(lines)


def parse_file(path: str, chunk_lines: int = 500_000) -> tuple[pd.DataFrame, pd.DataFrame]:
    parts, bads = [], []
    for lines, start in read_chunks(path, chunk_lines):
        d, b = parse_chunk(lines, start)
        parts.append(d)
        bads.append(b)
    return pd.concat(parts, ignore_index=True), pd.concat(bads, ignore_index=True)

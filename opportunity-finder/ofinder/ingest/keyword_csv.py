"""Keyword CSV adapter.

Google Keyword Planner's own export is the expected input. Its historical-metrics
CSV is wide: one column per month, headed either 'Searches: Nov 2024' or
'2024-11' depending on where you exported it from. Both are accepted, as is a
long format (keyword, month, searches) for data assembled by hand.

Keyword Planner quirks this handles:
  - thousands separators ('1,300')
  - blank / '-' / '0' cells for months with no data
  - a UTF-16 / tab-separated export (the default when you use 'Download' in the
    Google Ads UI rather than the API)
  - two header rows above the real header
"""

from __future__ import annotations

import csv
import re
from datetime import datetime, timezone
from pathlib import Path

from .base import KeywordRecord

_MONTH_ISO = re.compile(r"(?:^|[\s:])(\d{4})-(\d{1,2})$")
_MONTH_WORDY = re.compile(
    r"(?:searches|volume)?\s*:?\s*([a-z]{3,9})\.?\s*(\d{4})$", re.I
)
_MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"],
        start=1,
    )
}


def _parse_month(header: str) -> str | None:
    h = header.strip().strip('"')
    m = _MONTH_ISO.search(h)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}"
    m = _MONTH_WORDY.search(h)
    if m:
        mon = _MONTHS.get(m.group(1)[:3].lower())
        if mon:
            return f"{m.group(2)}-{mon:02d}"
    return None


def _parse_int(cell: str | None) -> int | None:
    if cell is None:
        return None
    c = cell.strip().replace(",", "").replace('"', "")
    if c in ("", "-", "--", "N/A", "n/a"):
        return None
    # Keyword Planner sometimes gives a banded value like '1K - 10K'; take the floor.
    band = re.match(r"^([\d.]+)\s*([KM]?)\s*[-–]", c, re.I)
    if band:
        mult = {"": 1, "K": 1_000, "M": 1_000_000}[band.group(2).upper()]
        return int(float(band.group(1)) * mult)
    try:
        return int(float(c))
    except ValueError:
        return None


def _open(path: Path):
    """Keyword Planner's UI export is UTF-16 TSV; the API export is UTF-8 CSV."""
    head = path.open("rb").read(4)
    if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return path.open(encoding="utf-16", newline=""), "\t"
    text = path.open(encoding="utf-8-sig", newline="")
    first = text.readline()
    text.seek(0)
    return text, "\t" if first.count("\t") > first.count(",") else ","


def _find_header(rows: list[list[str]]) -> int:
    """Keyword Planner prepends a title row and a blank row before the header."""
    for i, row in enumerate(rows[:5]):
        lowered = [c.strip().lower() for c in row]
        if any(c in ("keyword", "search term", "phrase") for c in lowered):
            return i
    return 0


def read(path: str | Path, captured_at: str | None = None) -> list[KeywordRecord]:
    path = Path(path)
    captured_at = captured_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    handle, delimiter = _open(path)
    with handle:
        rows = [r for r in csv.reader(handle, delimiter=delimiter) if any(c.strip() for c in r)]
    if not rows:
        return []

    hdr_i = _find_header(rows)
    header = [c.strip() for c in rows[hdr_i]]
    lowered = [c.lower() for c in header]
    body = rows[hdr_i + 1 :]

    def col(*names: str) -> int | None:
        for n in names:
            if n in lowered:
                return lowered.index(n)
        return None

    kw_i = col("keyword", "search term", "phrase")
    if kw_i is None:
        raise ValueError(f"{path}: no 'keyword' column found in header {header}")

    month_cols = {i: m for i, h in enumerate(header) if (m := _parse_month(h))}
    if month_cols:
        records = []
        for row in body:
            if kw_i >= len(row) or not row[kw_i].strip():
                continue
            volumes = {
                month: v
                for i, month in month_cols.items()
                if i < len(row) and (v := _parse_int(row[i])) is not None
            }
            records.append(
                KeywordRecord(
                    phrase=row[kw_i].strip(),
                    volumes=volumes,
                    source="keyword_csv",
                    captured_at=captured_at,
                    source_ref=str(path),
                )
            )
        return records

    # Long format: keyword, month, searches
    month_i, vol_i = col("month", "period"), col("searches", "volume", "search_volume")
    if month_i is None or vol_i is None:
        raise ValueError(
            f"{path}: expected month columns (e.g. '2025-04' or 'Searches: Apr 2025'), "
            f"or a long format with 'month' and 'searches' columns. Got: {header}"
        )
    acc: dict[str, dict[str, int]] = {}
    for row in body:
        if kw_i >= len(row) or not row[kw_i].strip():
            continue
        month, searches = _parse_month(row[month_i]), _parse_int(row[vol_i])
        if month is None or searches is None:
            continue
        acc.setdefault(row[kw_i].strip(), {})[month] = searches
    return [
        KeywordRecord(
            phrase=phrase, volumes=vols, source="keyword_csv",
            captured_at=captured_at, source_ref=str(path),
        )
        for phrase, vols in acc.items()
    ]

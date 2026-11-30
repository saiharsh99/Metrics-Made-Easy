"""Size normalisation.

Ceramic pots are listed in inches, centimetres, millimetres, and sometimes as
'small / medium / large' with no number at all. Everything normalises to inches
so that Google demand for '6 inch ceramic pot' can be compared against Amazon
supply at 6 inches, whatever unit the listing used.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# The size ladder we report on. Covers the full ceramic-pot range sold in India,
# from succulent minis to floor planters.
SIZE_LADDER_IN: tuple[float, ...] = (
    2, 2.5, 3, 3.5, 4, 5, 6, 7, 8, 9, 10, 12, 14, 16, 18, 20, 24,
)

# Listings that only say 'medium'. Midpoints chosen from Amazon.in listing norms;
# deliberately coarse, and flagged as such in the confidence label.
WORD_SIZES_IN: dict[str, float] = {
    "mini": 2.5,
    "extra small": 3,
    "xs": 3,
    "small": 4,
    "s": 4,
    "medium": 6,
    "m": 6,
    "large": 10,
    "l": 10,
    "extra large": 14,
    "xl": 14,
    "xxl": 18,
    "floor": 16,
}

_NUM = r"(\d+(?:\.\d+)?)"
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(rf"{_NUM}\s*(?:inch(?:es)?|inchs|in\b|\"|'')", re.I), "in"),
    (re.compile(rf"{_NUM}\s*(?:centimet(?:re|er)s?|cms?\b)", re.I), "cm"),
    (re.compile(rf"{_NUM}\s*(?:millimet(?:re|er)s?|mm\b)", re.I), "mm"),
    (re.compile(rf"{_NUM}\s*(?:feet|foot|ft\b)", re.I), "ft"),
)

_TO_INCHES = {"in": 1.0, "cm": 1 / 2.54, "mm": 1 / 25.4, "ft": 12.0}


@dataclass(frozen=True)
class ParsedSize:
    inches: float
    bucket: float
    label: str
    precise: bool  # False when derived from a word like 'medium'


def parse_size(text: str | None) -> ParsedSize | None:
    """Pull the pot size out of free text. Returns None if nothing size-like."""
    if not text:
        return None
    for pattern, unit in _PATTERNS:
        m = pattern.search(text)
        if m:
            inches = float(m.group(1)) * _TO_INCHES[unit]
            if not 0.5 <= inches <= 60:  # guard against matching '12 months warranty'
                continue
            return ParsedSize(
                inches=round(inches, 2),
                bucket=nearest_bucket(inches),
                label=m.group(0).strip(),
                precise=True,
            )
    low = text.lower()
    for word, inches in sorted(WORD_SIZES_IN.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"\b{re.escape(word)}\b", low):
            return ParsedSize(
                inches=inches, bucket=nearest_bucket(inches), label=word, precise=False
            )
    return None


def nearest_bucket(inches: float) -> float:
    """Snap a measurement to the nearest rung on the reported size ladder.

    An exact tie (11.0in, between the 10in and 12in rungs) snaps down, so a
    listing is never credited with serving a larger size than it measures.
    """
    return min(SIZE_LADDER_IN, key=lambda b: (abs(b - inches), b))


def bucket_label(bucket: float) -> str:
    whole = int(bucket)
    return f'{whole}"' if bucket == whole else f'{bucket}"'

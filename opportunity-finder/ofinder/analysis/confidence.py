"""Confidence labelling.

A gap computed off four keywords and eleven SKUs is a hint, not a finding, and a
brief that doesn't say so is worse than no brief. Confidence is deliberately
coarse - three labels, each with the reasons attached - because precision here
would be false precision.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

# A 24-month trend read off fewer months than this is not a trend.
MIN_MONTHS = 18
# Below this many keywords, one odd phrase moves the whole attribute.
MIN_KEYWORDS = 3
# Supply counted from a thin catalogue read understates competition.
MIN_CATALOGUE = 40
# Price and assortment move; a stale catalogue read is a stale gap.
STALE_DAYS = 45


@dataclass
class Confidence:
    label: str  # 'high' | 'medium' | 'low'
    reasons: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        return self.label


def _age_days(captured_at: str | None, today: date) -> int | None:
    if not captured_at:
        return None
    try:
        return (today - datetime.fromisoformat(captured_at).date()).days
    except ValueError:
        return None


def assess(
    *,
    months_covered: int,
    keyword_count: int,
    catalogue_size: int,
    catalogue_captured_at: str | None = None,
    imprecise_sizes: int = 0,
    llm_mapped: int = 0,
    today: date | None = None,
) -> Confidence:
    today = today or date.today()
    reasons: list[str] = []
    demotions = 0

    if months_covered < MIN_MONTHS:
        reasons.append(
            f"only {months_covered} months of search history (want {MIN_MONTHS}+), "
            "so the growth figure is shaky"
        )
        demotions += 1
    if keyword_count < MIN_KEYWORDS:
        reasons.append(
            f"{keyword_count} keyword(s) supporting this attribute - one unusual "
            "phrase can carry the whole score"
        )
        demotions += 1
    if catalogue_size < MIN_CATALOGUE:
        reasons.append(
            f"catalogue read covers only {catalogue_size} SKUs, so supply is "
            "probably understated"
        )
        demotions += 1

    age = _age_days(catalogue_captured_at, today)
    if age is not None and age > STALE_DAYS:
        reasons.append(f"catalogue data is {age} days old")
        demotions += 1

    if imprecise_sizes:
        reasons.append(
            f"{imprecise_sizes} SKU(s) had size inferred from words like 'medium' "
            "rather than a measurement"
        )
    if llm_mapped:
        reasons.append(f"{llm_mapped} phrase(s) mapped by the LLM rather than exact terms")

    label = "high" if demotions == 0 else "medium" if demotions == 1 else "low"
    return Confidence(label=label, reasons=reasons)

"""Opportunity briefs.

One page per shortlisted attribute: what the demand looks like, what the
catalogue offers against it, which SKUs you would be competing with, and how
much to trust the read. Every figure here traces to rows in the workspace DB.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict

from .analysis.gap import GROWTH_CAP, AttributeGap
from .sizes import bucket_label


def _inr(v: float | None) -> str:
    return f"₹{v:,.0f}" if v else "-"


def shortlist(gaps: list[AttributeGap], limit: int = 10, min_confidence: str | None = None) -> list[AttributeGap]:
    rank = {"low": 0, "medium": 1, "high": 2}
    out = gaps
    if min_confidence:
        floor = rank[min_confidence]
        out = [g for g in out if rank[str(g.confidence)] >= floor]
    return out[:limit]


def summary_table(gaps: list[AttributeGap]) -> str:
    lines = [
        "| # | Attribute | Kind | Demand (12mo) | Growth | SKUs | % of catalogue | Score | Confidence |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for i, g in enumerate(gaps, 1):
        lines.append(
            f"| {i} | {g.label} | {g.kind} | {g.demand_recent:,} | {g.growth}x | "
            f"{g.supply} | {g.supply_share:.0%} | {g.score} | {g.confidence} |"
        )
    return "\n".join(lines)


def brief(g: AttributeGap, category_name: str) -> str:
    out = [f"## {g.label}", ""]
    out.append(
        f"**Score {g.score}/100** · demand {g.demand_recent:,} searches in the last "
        f"12 months, up {g.growth}x on the year before · {g.supply} of "
        f"{g.catalogue_size} SKUs in the catalogue read compete here "
        f"({g.supply_share:.0%}) · confidence **{g.confidence}**"
    )
    out.append("")

    out.append("**Demand evidence — what people search for**")
    out.append("")
    if g.top_keywords:
        out.append("| Keyword | Searches (12mo) |")
        out.append("|---|---|")
        for phrase, vol in g.top_keywords:
            out.append(f"| {phrase} | {vol:,} |")
        if g.keyword_count > len(g.top_keywords):
            out.append(f"| _+{g.keyword_count - len(g.top_keywords)} more keywords_ | |")
    else:
        out.append("_No keyword detail recorded._")
    out.append("")

    out.append("**Supply evidence — what Amazon.in already sells**")
    out.append("")
    if g.competitors:
        out.append("| Brand | Listing | Price |")
        out.append("|---|---|---|")
        for c in g.competitors:
            title = (c["title"] or "")[:70]
            link = f"[{title}]({c['url']})" if c.get("url") else title
            out.append(f"| {c['brand'] or '-'} | {link} | {_inr(c['price_inr'])} |")
        if g.supply > len(g.competitors):
            out.append(f"| _+{g.supply - len(g.competitors)} more SKUs_ | | |")
    else:
        out.append(
            "_Nothing in the catalogue read competes on this attribute._ "
            "Either genuinely open, or the catalogue read missed it — check the "
            "catalogue size before acting on it."
        )
    out.append("")

    out.append("**What this suggests**")
    out.append("")
    for line in _implications(g):
        out.append(f"- {line}")
    out.append("")

    out.append(f"**Confidence: {g.confidence}**")
    out.append("")
    if g.confidence and g.confidence.reasons:
        for r in g.confidence.reasons:
            out.append(f"- {r}")
    else:
        out.append("- Full 24-month history, enough keywords, and a catalogue read of usable depth.")
    out.append("")
    return "\n".join(out)


def _implications(g: AttributeGap) -> list[str]:
    out: list[str] = []
    if g.kind == "size" and g.size_bucket:
        out.append(
            f"Launch size: {bucket_label(g.size_bucket)} "
            f"({g.size_bucket * 2.54:.0f} cm) diameter."
        )
        if g.supply == 0:
            out.append("No SKU in the read serves this size — the shelf is empty, not just thin.")
        elif g.supply_share < 0.05:
            out.append(
                f"Only {g.supply} of {g.catalogue_size} SKUs serve this size while "
                f"demand grew {g.growth}x."
            )
    if g.kind == "problem":
        out.append(
            "This is a complaint-shaped attribute: people are searching for the "
            "absence of a problem. Phase 2 (review mining) is what confirms whether "
            "brands are failing on it."
        )
    if g.kind == "feature" and g.growth >= 1.5:
        out.append(
            f"Feature demand is growing {g.growth}x while {g.supply_share:.0%} of the "
            "catalogue offers it — a differentiation angle on an existing size."
        )
    if g.kind == "occasion":
        out.append("Occasion-led positioning: consider which size and price this occasion implies.")
    if g.price_band:
        lo, hi = g.price_band
        out.append(f"Competing price band: {_inr(lo)}–{_inr(hi)}.")
    else:
        out.append("No competing price data — price has to be set from adjacent sizes.")
    if g.demand_prior == 0:
        out.append(
            f"No search volume in the prior 12 months, so growth is reported at the "
            f"{GROWTH_CAP:g}x cap rather than measured. Treat it as new demand, not as a multiple."
        )
    return out


def render(
    gaps: list[AttributeGap], category_name: str, workspace: str, shortlist_size: int = 10
) -> str:
    top = shortlist(gaps, limit=shortlist_size)
    parts = [
        f"# Opportunity brief — {category_name}",
        "",
        "Phase 1: Google demand × Amazon.in supply. Geography: India.",
        "",
        f"{len(gaps)} attributes had measurable demand in the last 12 months. "
        f"Top {len(top)} by demand-supply gap:",
        "",
        summary_table(top),
        "",
        "**How to read the score.** `growth × 12-month demand ÷ (competing SKUs + 1)`, "
        "rescaled so the top attribute in this category is 100. It ranks within a "
        "category; it does not compare across categories.",
        "",
        "---",
        "",
    ]
    for g in top:
        parts.append(brief(g, category_name))
        parts.append("---")
        parts.append("")
    parts.append(
        f"_Every figure traces to the workspace at `{workspace}`: "
        "`keyword` / `keyword_volume` for demand, `product` / `product_attribute` "
        "for supply, each row carrying its source and capture date._"
    )
    return "\n".join(parts)


def render_json(gaps: list[AttributeGap]) -> str:
    def encode(g: AttributeGap) -> dict:
        d = asdict(g)
        d["confidence"] = {
            "label": str(g.confidence),
            "reasons": g.confidence.reasons if g.confidence else [],
        }
        d["supply_share"] = round(g.supply_share, 4)
        return d

    return json.dumps([encode(g) for g in gaps], indent=2)

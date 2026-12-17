"""Deterministic number crunching. The LLM is bad at arithmetic, so totals,
changes, shares and rankings are computed here and handed to it as facts it
may quote, already formatted."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .warehouse import QueryResult

_TIME_COL = re.compile(r"date|day|week|month|quarter|year|period|time", re.I)
_ISO_DATE = re.compile(r"^\d{4}-\d{2}(-\d{2})?")
_PCT_COL = re.compile(r"pct|percent|rate|share|ratio|margin_pct|conversion", re.I)
_MONEY_COL = re.compile(r"revenue|sales|cost|profit|amount|spend|price|value|gmv|aov|margin(?!_pct)", re.I)


@dataclass
class Fact:
    query_id: str
    label: str      # e.g. "revenue latest (2026-06)"
    display: str    # formatted value as it may appear on a slide, e.g. "$1.24M"
    value: float
    kind: str       # currency | percent | number

    @property
    def text(self) -> str:
        return f"{self.label}: {self.display}" if self.label else ""


class Formatter:
    def __init__(self, metric_formats: dict[str, str] | None = None, currency: str = "$"):
        self.metric_formats = {k.lower(): v for k, v in (metric_formats or {}).items()}
        self.currency = currency

    def kind(self, column: str) -> str:
        if column.lower() in self.metric_formats:
            return self.metric_formats[column.lower()]
        if _PCT_COL.search(column):
            return "percent"
        if _MONEY_COL.search(column):
            return "currency"
        return "number"

    @staticmethod
    def _human(x: float) -> str:
        a = abs(x)
        if a >= 1e9:
            return f"{x / 1e9:.2f}B"
        if a >= 1e6:
            return f"{x / 1e6:.2f}M"
        if a >= 1e4:
            return f"{x / 1e3:.1f}K"
        if float(x).is_integer():
            return f"{int(x):,}"
        return f"{x:,.2f}"

    def fmt(self, x: float, kind: str) -> str:
        if kind == "percent":  # stored as a fraction: 0.125 -> 12.5%
            return f"{x * 100:.1f}%"
        if kind == "currency":
            s = self._human(abs(x))
            return f"-{self.currency}{s}" if x < 0 else f"{self.currency}{s}"
        return self._human(x)


def is_numeric(values: list) -> bool:
    vals = [v for v in values if v is not None]
    return bool(vals) and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals)


def is_time_like(column: str, values: list) -> bool:
    if _TIME_COL.search(column):
        return True
    vals = [v for v in values if v is not None]
    return bool(vals) and all(isinstance(v, str) and _ISO_DATE.match(v) for v in vals)


def label_column(r: QueryResult) -> str | None:
    for c in r.columns:
        if not is_numeric(r.column(c)):
            return c
    return None


def numeric_columns(r: QueryResult) -> list[str]:
    return [c for c in r.columns if is_numeric(r.column(c))]


def analyse(r: QueryResult, f: Formatter) -> list[Fact]:
    facts: list[Fact] = []
    if not r.rows:
        return [Fact(r.id, f"{r.id} rows", "query returned no rows", 0, "number")]

    def add(label, value, kind, display=None):
        facts.append(Fact(r.id, label, display or f.fmt(value, kind), float(value), kind))

    label = label_column(r)
    nums = numeric_columns(r)[:4]

    if len(r.rows) == 1:
        for c in nums:
            v = r.column(c)[0]
            if v is not None:
                add(c, v, f.kind(c))
        return facts

    labels = r.column(label) if label else [str(i + 1) for i in range(len(r.rows))]
    time_like = label is not None and is_time_like(label, labels)

    for c in nums:
        kind = f.kind(c)
        vals = r.column(c)
        pairs = [(l, v) for l, v in zip(labels, vals) if v is not None]
        if not pairs:
            continue
        additive = kind != "percent"  # summing rates is meaningless
        total = sum(v for _, v in pairs)
        if additive:
            add(f"{c} total", total, kind)

        if time_like:
            (l0, v0), (l1, v1) = pairs[0], pairs[-1]
            add(f"{c} first ({l0})", v0, kind)
            add(f"{c} latest ({l1})", v1, kind)
            if kind == "percent":
                pp = (v1 - v0) * 100
                add(f"{c} change {l0} -> {l1}", pp, "number", f"{pp:+.1f} pp")
            elif v0:
                ch = (v1 - v0) / abs(v0)
                add(f"{c} change {l0} -> {l1}", ch, "percent", f"{ch * 100:+.1f}%")
                add(f"{c} change {l0} -> {l1} (absolute)", v1 - v0, kind)
            hi = max(pairs, key=lambda p: p[1])
            lo = min(pairs, key=lambda p: p[1])
            add(f"{c} peak ({hi[0]})", hi[1], kind)
            add(f"{c} low ({lo[0]})", lo[1], kind)
        else:
            ranked = sorted(pairs, key=lambda p: p[1], reverse=True)
            for rank, (l, v) in enumerate(ranked[:3], 1):
                add(f"{c} #{rank} ({l})", v, kind)
                if additive and total:
                    add(f"{c} share of total ({l})", v / total, "percent")
            if len(ranked) > 3:
                l, v = ranked[-1]
                add(f"{c} lowest ({l})", v, kind)
    return facts


def facts_text(facts: list[Fact]) -> str:
    return "\n".join(f"- [{x.query_id}] {x.text}" for x in facts if x.text)

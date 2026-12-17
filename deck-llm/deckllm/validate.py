"""Checks run on every generated deck before it is rendered.

1. References: charts/tables point at real queries and columns.
2. Number tracing: every number on a slide must match a query result or a
   computed fact, within the precision it is written with. This is the main
   guard against hallucinated figures."""

from __future__ import annotations

import re

from .analysis import Fact, is_numeric
from .schema import Deck
from .warehouse import QueryResult

_DATE = re.compile(r"\b\d{4}-\d{2}(-\d{2})?\b")
_NUM = re.compile(
    r"(?<![A-Za-z0-9.])([-+]?)[$€£₹]?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s?([KMB](?![A-Za-z])|%)?",
)
_MULT = {"K": 1e3, "M": 1e6, "B": 1e9}


def extract_numbers(text: str) -> list[tuple[str, float, float, bool]]:
    """-> (token, value, tolerance, is_percent). Skips years, small counts, Q3/FY24."""
    out = []
    for m in _NUM.finditer(_DATE.sub(" ", text)):
        sign, whole, frac, suffix = m.groups()
        suffix = (suffix or "").upper()
        digits = whole.replace(",", "")
        value = float(digits + (frac or ""))
        if not suffix and not frac and "," not in whole:
            n = int(digits)
            if n <= 12 or 1990 <= n <= 2100:
                continue  # "top 5", "3 regions", years
        unit = 10 ** -(len(frac) - 1) if frac else 1.0
        mult = _MULT.get(suffix, 1.0)
        tol = unit * mult * 0.5 + 1e-9
        if sign == "-":
            value = -value
        out.append((m.group(0).strip(), value * mult, tol, suffix == "%"))
    return out


def allowed_numbers(results: dict[str, QueryResult], facts: list[Fact]) -> tuple[list[float], list[float]]:
    plain, pct = [], []
    for r in results.values():
        for c in r.columns:
            vals = r.column(c)
            if is_numeric(vals):
                plain += [float(v) for v in vals if v is not None]
    for f in facts:
        (pct if f.kind == "percent" else plain).append(f.value)
    # Fractions may be written as percentages (0.125 -> 12.5%), percentages as-is.
    pct_values = [v * 100 for v in pct + plain if abs(v) <= 1.5] + [v for v in plain if abs(v) <= 100]
    return plain + [abs(v) for v in plain], pct_values + [abs(v) for v in pct_values]


def untraced_numbers(deck: Deck, results: dict[str, QueryResult], facts: list[Fact]) -> list[str]:
    plain, pct = allowed_numbers(results, facts)
    issues = []
    for i, s in enumerate(deck.slides, 1):
        texts = [s.title, s.subtitle or "", *s.bullets]
        for k in s.kpis:
            texts += [k.value, k.delta or ""]
        for t in texts:
            for token, value, tol, is_pct in extract_numbers(t):
                pool = pct if is_pct else plain
                if not any(abs(value - a) <= max(tol, abs(a) * 1e-6) for a in pool):
                    issues.append(f"slide {i}: '{token}' in \"{t}\" does not match any query result or fact")
    return issues


def reference_errors(deck: Deck, results: dict[str, QueryResult]) -> list[str]:
    errs = []
    for i, s in enumerate(deck.slides, 1):
        for spec, kind in ((s.chart, "chart"), (s.table, "table")):
            if spec is None:
                continue
            r = results.get(spec.query_id)
            if r is None:
                errs.append(f"slide {i}: {kind} uses unknown query_id '{spec.query_id}' (have {list(results)})")
                continue
            if not r.rows:
                errs.append(f"slide {i}: {kind} uses '{spec.query_id}', which returned no rows")
            if kind == "chart":
                for col in [spec.x, *spec.y]:
                    if col not in r.columns:
                        errs.append(f"slide {i}: chart column '{col}' not in {spec.query_id} columns {r.columns}")
                for col in spec.y:
                    if col in r.columns and not is_numeric(r.column(col)):
                        errs.append(f"slide {i}: chart y column '{col}' is not numeric")
                if spec.type == "pie" and len(spec.y) != 1:
                    errs.append(f"slide {i}: pie charts take exactly one y column")
            elif spec.columns:
                for col in spec.columns:
                    if col not in r.columns:
                        errs.append(f"slide {i}: table column '{col}' not in {spec.query_id} columns {r.columns}")
    return errs

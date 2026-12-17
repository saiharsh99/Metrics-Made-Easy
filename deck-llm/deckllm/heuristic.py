"""Rule-based planner and writer used by the `mock` backend.

They need no GPU, so the whole pipeline (warehouse -> facts -> deck ->
.pptx) can be tested anywhere. They also serve as the baseline a model has
to beat."""

from __future__ import annotations

import re

from .analysis import Fact, is_time_like, label_column, numeric_columns, Formatter
from .schema import ChartSpec, Deck, Kpi, PlannedQuery, QueryPlan, Slide, TableSpec
from .semantic import Context
from .warehouse import QueryResult


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40] or "q"


class HeuristicPlanner:
    def plan(self, request: str, ctx: Context, max_queries: int) -> QueryPlan:
        if not ctx.examples:
            raise ValueError("mock backend needs example_queries in the semantic layer that match the request")
        queries, seen = [], set()
        for e in ctx.examples[:max_queries]:
            qid = e.get("id") or _slug(e["question"])
            if qid not in seen:
                seen.add(qid)
                queries.append(PlannedQuery(id=qid, purpose=e["question"], sql=e["sql"]))
        return QueryPlan(queries=queries)


class HeuristicWriter:
    def __init__(self, formatter: Formatter):
        self.fmt = formatter

    def write(self, request: str, audience: str, results: dict[str, QueryResult],
              facts: list[Fact]) -> Deck:
        by_q: dict[str, list[Fact]] = {}
        for f in facts:
            by_q.setdefault(f.query_id, []).append(f)

        slides = [Slide(layout="title", title=request[:1].upper() + request[1:],
                        subtitle=f"Prepared for: {audience}")]

        def first(fs, *keys):
            for key in keys:
                for f in fs:
                    if key in f.label:
                        return f
            return fs[0] if fs else None

        def say(f: Fact) -> str:
            text = f.text.replace("_", " ")
            return text[:1].upper() + text[1:]

        kpis, seen = [], set()
        for fs in by_q.values():
            f = first(fs, " change ", " latest", " #1", " total")
            if f and f.display not in seen:
                seen.add(f.display)
                label = f.label.replace("_", " ")
                kpis.append(Kpi(label=label[:1].upper() + label[1:], value=f.display))
        slides.append(Slide(layout="kpi", title="Headline numbers", kpis=kpis[:4]))

        for qid, r in results.items():
            x, nums = label_column(r), numeric_columns(r)
            fs = [f for f in by_q.get(qid, []) if "share" not in f.label and "absolute" not in f.label]
            order = (" change ", " latest", " peak", " #1", " #2", " lowest", " total")
            ranked = sorted(fs, key=lambda f: next((i for i, k in enumerate(order) if k in f.label), 99))
            bullets = [say(f) for f in ranked[:3]]
            title = qid.replace("_", " ").capitalize()
            if x and nums and len(r.rows) > 1:
                # plot the measure the query is about (margin_by_category -> gross_margin_pct)
                words = set(qid.split("_"))
                main = next((c for c in nums if words & set(c.split("_"))), nums[0])
                kind = self.fmt.kind(main)
                y = [main] + [c for c in nums if c != main and self.fmt.kind(c) == kind][:1]
                ctype = "line" if is_time_like(x, r.column(x)) else "bar"
                slides.append(Slide(layout="chart", title=title, bullets=bullets,
                                    chart=ChartSpec(type=ctype, query_id=qid, x=x, y=y),
                                    notes=f"{r.purpose}\n\nSource query:\n{r.sql}"))
            else:
                slides.append(Slide(layout="table", title=title, table=TableSpec(query_id=qid),
                                    notes=f"{r.purpose}\n\nSource query:\n{r.sql}"))

        takeaways = [say(f) for fs in by_q.values() if (f := first(fs, " change ", " #1", " total"))][:4]
        if takeaways:
            slides.append(Slide(layout="bullets", title="Key takeaways", bullets=takeaways))
        return Deck(title=request, audience=audience, slides=slides)

"""Structured outputs the LLM must produce. The model never draws slides or
re-types data series: charts and tables point at a query result by id."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

QUERY_ID = r"^[a-z][a-z0-9_]{0,40}$"


# ---------- step 2: query planning ----------

class PlannedQuery(BaseModel):
    id: str = Field(pattern=QUERY_ID, description="short snake_case id, e.g. revenue_by_month")
    purpose: str = Field(description="what this query answers, one sentence")
    sql: str = Field(description="a single read-only SELECT statement")


class QueryPlan(BaseModel):
    queries: list[PlannedQuery] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self):
        ids = [q.id for q in self.queries]
        if len(ids) != len(set(ids)):
            raise ValueError("query ids must be unique")
        return self


class SqlFix(BaseModel):
    sql: str


# ---------- step 4: the deck ----------

class Kpi(BaseModel):
    label: str
    value: str = Field(description="formatted value copied from DATA, e.g. '$1.24M'")
    delta: str | None = Field(default=None, description="e.g. '+12.5% vs Q2'")


class ChartSpec(BaseModel):
    type: Literal["bar", "line", "pie"]
    query_id: str = Field(description="id of the query whose result feeds the chart")
    x: str = Field(description="column used for categories / x-axis")
    y: list[str] = Field(min_length=1, description="numeric column(s) to plot")
    title: str | None = None


class TableSpec(BaseModel):
    query_id: str
    columns: list[str] | None = Field(default=None, description="subset/order of columns; null = all")
    max_rows: int = Field(default=10, ge=1, le=25)


Layout = Literal["title", "section", "bullets", "kpi", "chart", "table"]


class Slide(BaseModel):
    layout: Layout
    title: str = Field(description="action title: the insight, not the topic")
    subtitle: str | None = None
    bullets: list[str] = Field(default_factory=list)
    kpis: list[Kpi] = Field(default_factory=list)
    chart: ChartSpec | None = None
    table: TableSpec | None = None
    notes: str = Field(default="", description="speaker notes")

    @model_validator(mode="after")
    def _layout_fields(self):
        need = {"kpi": ("kpis", self.kpis), "chart": ("chart", self.chart),
                "table": ("table", self.table), "bullets": ("bullets", self.bullets)}
        if self.layout in need and not need[self.layout][1]:
            raise ValueError(f"layout '{self.layout}' requires '{need[self.layout][0]}'")
        if self.layout == "kpi" and len(self.kpis) > 4:
            raise ValueError("kpi slides hold at most 4 kpis")
        if len(self.bullets) > 6:
            raise ValueError("at most 6 bullets per slide")
        return self


class Deck(BaseModel):
    title: str
    audience: str
    slides: list[Slide] = Field(min_length=1)

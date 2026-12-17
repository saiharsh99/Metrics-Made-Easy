"""request -> retrieve -> plan SQL -> run -> analyse -> write deck -> validate -> render -> log"""

from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from . import prompts
from .analysis import Fact, Formatter, analyse, facts_text
from .heuristic import HeuristicPlanner, HeuristicWriter
from .llm import ChatLLM, LLMError
from .render import Renderer
from .schema import Deck, QueryPlan, SqlFix
from .semantic import Context, SemanticLayer
from .validate import reference_errors, untraced_numbers
from .warehouse import QueryResult, UnsafeSQL, Warehouse


@dataclass
class RunResult:
    deck: Deck
    results: dict[str, QueryResult]
    facts: list[Fact]
    issues: list[str] = field(default_factory=list)
    pptx_path: Path | None = None
    run_path: Path | None = None

    @property
    def needs_review(self) -> bool:
        return bool(self.issues)


def _results_text(results: dict[str, QueryResult], max_rows: int = 15) -> str:
    out = []
    for r in results.values():
        out.append(f"### {r.id} - {r.purpose}\ncolumns: {r.columns} ({len(r.rows)} rows"
                   f"{', truncated' if r.truncated else ''})")
        out += [f"  {row}" for row in r.rows[:max_rows]]
        if len(r.rows) > max_rows:
            out.append(f"  ... {len(r.rows) - max_rows} more rows")
    return "\n".join(out)


class Pipeline:
    def __init__(self, cfg: dict, llm: ChatLLM | None = None, log=print):
        """llm=None -> rule-based mock backend (no model needed)."""
        self.cfg, self.llm, self.log = cfg, llm, log
        self.semantic = SemanticLayer.load(cfg["semantic_layer"])
        wh = cfg["warehouse"]
        self.wh = Warehouse(wh["url"], wh.get("dialect"), wh.get("max_rows", 1000))
        formats = {m["name"]: m["format"] for m in self.semantic.metrics if m.get("format")}
        self.fmt = Formatter(formats, self.semantic.business.get("currency_symbol", "$"))
        self.max_queries = cfg.get("max_queries", 4)
        self.repair_rounds = cfg.get("max_repair_rounds", 2)

    # ---------- steps ----------
    def plan(self, request: str, audience: str, ctx: Context) -> QueryPlan:
        if self.llm is None:
            return HeuristicPlanner().plan(request, ctx, self.max_queries)
        system = prompts.PLANNER_SYSTEM.format(dialect=self.wh.dialect, max_queries=self.max_queries)
        user = prompts.PLANNER_USER.format(request=request, audience=audience, context=ctx.as_text())
        plan = self.llm.complete_json(system, user, QueryPlan)
        plan.queries = plan.queries[: self.max_queries]
        return plan

    def execute(self, plan: QueryPlan, ctx: Context, issues: list[str]) -> dict[str, QueryResult]:
        results = {}
        for q in plan.queries:
            sql = q.sql
            for attempt in range(self.repair_rounds + 1):
                try:
                    results[q.id] = self.wh.run(q.id, q.purpose, sql)
                    self.log(f"[sql] {q.id}: {len(results[q.id].rows)} rows")
                    break
                except (UnsafeSQL, SQLAlchemyError) as e:
                    err = str(e).splitlines()[0][:500]
                    self.log(f"[sql] {q.id} failed: {err}")
                    if self.llm is None or attempt == self.repair_rounds:
                        issues.append(f"query {q.id} dropped: {err}")
                        break
                    fix = self.llm.complete_json(
                        prompts.PLANNER_SYSTEM.format(dialect=self.wh.dialect, max_queries=self.max_queries),
                        prompts.SQL_FIX_USER.format(sql=sql, error=err, context=ctx.as_text()), SqlFix)
                    sql = fix.sql
        if not results:
            raise RuntimeError("no query succeeded; see log. Check the semantic layer matches the warehouse.")
        return results

    def write(self, request, audience, results, facts) -> tuple[Deck, list[str]]:
        if self.llm is None:
            deck = HeuristicWriter(self.fmt).write(request, audience, results, facts)
            return deck, self._check(deck, results, facts)

        lo, hi = self.cfg.get("slides", [5, 10])
        system = prompts.WRITER_SYSTEM.format(
            business=self.semantic.business.get("description", ""),
            tone=self.semantic.tone_for(audience), min_slides=lo, max_slides=hi)
        user = prompts.WRITER_USER.format(request=request, audience=audience,
                                          facts=facts_text(facts), results=_results_text(results))
        deck = self.llm.complete_json(system, user, Deck)
        issues = self._check(deck, results, facts)
        for _ in range(self.repair_rounds):
            if not issues:
                break
            self.log(f"[deck] repairing {len(issues)} issue(s)")
            repair = (f"{user}\n\nYOUR PREVIOUS DECK:\n{deck.model_dump_json()}\n\n"
                      + prompts.REPAIR_USER.format(issues="\n".join(f"- {i}" for i in issues)))
            try:
                deck = self.llm.complete_json(system, repair, Deck)
            except LLMError as e:
                self.log(f"[deck] repair failed: {e}")
                break
            issues = self._check(deck, results, facts)
        return deck, issues

    def _check(self, deck, results, facts) -> list[str]:
        issues = reference_errors(deck, results)
        if self.cfg.get("strict_numbers", True):
            issues += untraced_numbers(deck, results, facts)
        return issues

    # ---------- whole run ----------
    def generate(self, request: str, audience: str = "exec", out: str | Path | None = None) -> RunResult:
        issues: list[str] = []
        ctx = self.semantic.retrieve(request, examples_k=max(3, self.max_queries))
        plan = self.plan(request, audience, ctx)
        results = self.execute(plan, ctx, issues)
        facts = [f for r in results.values() for f in analyse(r, self.fmt)]
        deck, deck_issues = self.write(request, audience, results, facts)
        issues += deck_issues

        # Slides with broken references cannot be drawn: drop them, keep the rest.
        bad = {int(m.group(1)) for i in reference_errors(deck, results)
               if (m := re.match(r"slide (\d+):", i))}
        if bad:
            deck.slides = [s for n, s in enumerate(deck.slides, 1) if n not in bad] or deck.slides[:1]

        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        out = Path(out or Path(self.cfg["output_dir"]) / f"deck-{stamp}.pptx")
        run = RunResult(deck, results, facts, issues)
        run.pptx_path = self.render(deck, results, out)
        run.run_path = self.log_run(stamp, request, audience, ctx, plan, run)
        return run

    def render(self, deck: Deck, results: dict[str, QueryResult], out: Path) -> Path:
        r = Renderer(self.cfg.get("template"), self.cfg.get("layouts"), self.fmt)
        return r.render(deck, results, out)

    def log_run(self, stamp, request, audience, ctx, plan, run: RunResult) -> Path:
        """Every run is saved: edit `deck`, set review.approved, and it becomes Phase 2 training data."""
        path = Path(self.cfg["runs_dir"]) / f"run-{stamp}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "created": stamp,
            "backend": "mock" if self.llm is None else self.llm.model,
            "request": request,
            "audience": audience,
            "context": ctx.as_text(),
            "plan": plan.model_dump(),
            "results": {k: r.to_dict() for k, r in run.results.items()},
            "facts": [f.__dict__ for f in run.facts],
            "deck": run.deck.model_dump(),
            "issues": run.issues,
            "pptx": str(run.pptx_path),
            "review": {"approved": False, "notes": ""},
        }
        path.write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
        return path


def rerender(cfg: dict, run_path: str | Path, out: str | Path | None = None) -> tuple[Path, list[str]]:
    """Re-render a (possibly hand-edited) run file without touching the warehouse or the model.
    Returns the .pptx path and any numbers in the edited deck that no longer trace to the data."""
    record = json.loads(Path(run_path).read_text(encoding="utf-8"))
    deck = Deck.model_validate(record["deck"])
    results = {k: QueryResult(**v) for k, v in record["results"].items()}
    errs = reference_errors(deck, results)
    if errs:
        raise ValueError("deck has broken references:\n" + "\n".join(errs))
    semantic = SemanticLayer.load(cfg["semantic_layer"])
    formats = {m["name"]: m["format"] for m in semantic.metrics if m.get("format")}
    fmt = Formatter(formats, semantic.business.get("currency_symbol", "$"))
    facts = [Fact(**f) for f in record.get("facts", [])]
    out = Path(out or Path(run_path).with_suffix(".pptx"))
    path = Renderer(cfg.get("template"), cfg.get("layouts"), fmt).render(deck, results, out)
    return path, untraced_numbers(deck, results, facts)

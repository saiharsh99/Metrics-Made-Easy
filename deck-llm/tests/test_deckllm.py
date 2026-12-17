import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pptx import Presentation

from deckllm.analysis import Formatter, analyse
from deckllm.config import load_config
from deckllm.llm import ChatLLM, LLMError
from deckllm.pipeline import Pipeline, rerender
from deckllm.sample_data import build
from deckllm.schema import Deck, QueryPlan, Slide
from deckllm.validate import extract_numbers, reference_errors, untraced_numbers
from deckllm.warehouse import QueryResult, UnsafeSQL, guard_sql

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def cfg(tmp_path):
    cfg = load_config(ROOT / "config.yaml")
    db = tmp_path / "wh.db"
    build(db)
    cfg["warehouse"]["url"] = f"sqlite:///{db}"
    cfg["output_dir"], cfg["runs_dir"] = str(tmp_path / "out"), str(tmp_path / "runs")
    return cfg


# ---------- SQL guard ----------

@pytest.mark.parametrize("sql", [
    "SELECT 1",
    "WITH a AS (SELECT 1 AS x) SELECT x FROM a",
    "SELECT region FROM orders UNION SELECT region FROM targets",
])
def test_guard_allows_reads(sql):
    assert guard_sql(sql, "sqlite")


@pytest.mark.parametrize("sql", [
    "DELETE FROM orders",
    "DROP TABLE orders",
    "SELECT 1; DROP TABLE orders",
    "UPDATE orders SET revenue = 0",
    "INSERT INTO orders SELECT * FROM orders",
    "CREATE TABLE x AS SELECT 1",
])
def test_guard_blocks_writes(sql):
    with pytest.raises(UnsafeSQL):
        guard_sql(sql, "sqlite")


def test_sqlite_opened_read_only(cfg):
    from deckllm.warehouse import Warehouse
    from sqlalchemy import text

    wh = Warehouse(cfg["warehouse"]["url"])
    with pytest.raises(Exception):
        with wh.engine.connect() as c:
            c.execute(text("DELETE FROM orders"))


# ---------- number tracing ----------

def test_extract_numbers_skips_years_counts_and_labels():
    found = [t for t, *_ in extract_numbers("Top 5 regions in Q3 2026 (2026-03): $1.24M, up 12.5%, FY24")]
    assert found == ["$1.24M", "12.5%"]


def _result():
    return QueryResult("rev", "revenue by region", "SELECT", ["region", "revenue"],
                       [["East", 1_240_000.0], ["West", 980_000.0]])


def test_untraced_numbers_flags_invented_figures():
    r = {"rev": _result()}
    f = analyse(r["rev"], Formatter())
    ok = Deck(title="t", audience="exec", slides=[
        Slide(layout="bullets", title="East leads at $1.24M", bullets=["West at $980.0K"])])
    bad = Deck(title="t", audience="exec", slides=[
        Slide(layout="bullets", title="East leads at $1.5M", bullets=["Up 33% year on year"])])
    assert untraced_numbers(ok, r, f) == []
    issues = untraced_numbers(bad, r, f)
    assert len(issues) == 2 and "$1.5M" in issues[0]


def test_reference_errors():
    r = {"rev": _result()}
    deck = Deck.model_validate({"title": "t", "audience": "exec", "slides": [
        {"layout": "chart", "title": "x", "chart": {"type": "bar", "query_id": "nope", "x": "region", "y": ["revenue"]}},
        {"layout": "chart", "title": "y", "chart": {"type": "bar", "query_id": "rev", "x": "region", "y": ["region"]}},
    ]})
    errs = reference_errors(deck, r)
    assert any("unknown query_id" in e for e in errs) and any("not numeric" in e for e in errs)


def test_layout_requires_its_fields():
    with pytest.raises(ValueError):
        Slide(layout="chart", title="no chart")


# ---------- end to end, mock backend ----------

def test_mock_pipeline_end_to_end(cfg, tmp_path):
    run = Pipeline(cfg, llm=None, log=lambda *_: None).generate(
        "monthly revenue trend, regions, margin by category", out=tmp_path / "d.pptx")
    assert run.issues == []
    prs = Presentation(str(run.pptx_path))
    assert len(prs.slides) == len(run.deck.slides) >= 4
    assert any(sh.has_chart for s in prs.slides for sh in s.shapes)
    record = json.loads(run.run_path.read_text())
    assert record["review"] == {"approved": False, "notes": ""}

    # hand-edit the run log, re-render without the warehouse or the model
    record["deck"]["slides"][0]["title"] = "Edited title"
    record["deck"]["slides"][-1]["bullets"].append("Made-up figure of $9.99M")
    run.run_path.write_text(json.dumps(record))
    path, warnings = rerender(cfg, run.run_path, tmp_path / "edited.pptx")
    assert Presentation(str(path)).slides[0].shapes.title.text == "Edited title"
    assert len(warnings) == 1 and "$9.99M" in warnings[0]


# ---------- LLM client + repair loops with a fake model ----------

class FakeClient:
    """Mimics openai.OpenAI().chat.completions.create, replying from a script."""

    def __init__(self, replies):
        self.replies, self.calls = list(replies), []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw["messages"])
        content = self.replies.pop(0)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


def _llm(replies):
    return ChatLLM("http://unused/v1", "fake", client=FakeClient(replies))


def test_complete_json_retries_on_invalid_output():
    good = '{"queries": [{"id": "a", "purpose": "p", "sql": "SELECT 1"}]}'
    llm = _llm(["not json", "```json\n" + good + "\n```"])
    assert llm.complete_json("sys", "user", QueryPlan).queries[0].id == "a"
    assert "invalid" in llm.client.calls[1][-1]["content"]


def test_complete_json_gives_up():
    with pytest.raises(LLMError):
        _llm(["{}", "{}", "{}"]).complete_json("s", "u", QueryPlan, retries=2)


def test_llm_pipeline_repairs_sql_and_deck(cfg, tmp_path):
    plan = {"queries": [{"id": "rev_by_region", "purpose": "revenue by region",
                         "sql": "SELECT region, SUM(revnue) AS revenue FROM orders GROUP BY region"}]}
    fix = {"sql": "SELECT region, ROUND(SUM(revenue), 2) AS revenue FROM orders "
                  "GROUP BY region ORDER BY revenue DESC"}

    def deck(title):
        return {"title": "Regions", "audience": "exec", "slides": [
            {"layout": "title", "title": "Regional review"},
            {"layout": "chart", "title": title,
             "chart": {"type": "bar", "query_id": "rev_by_region", "x": "region", "y": ["revenue"]}}]}

    # first deck invents a number; the repair round removes it
    llm = _llm([json.dumps(plan), json.dumps(fix),
                json.dumps(deck("East leads with $5.55M")), json.dumps(deck("East leads every region"))])
    run = Pipeline(cfg, llm, log=lambda *_: None).generate("revenue by region", out=tmp_path / "r.pptx")
    assert run.issues == []
    assert run.deck.slides[1].title == "East leads every region"
    assert len(run.results["rev_by_region"].rows) == 4
    assert "$5.55M" in llm.client.calls[-1][-1]["content"]  # model was told what was wrong

"""End-to-end run over the sample dataset, through the CLI.

The sample data is synthetic and deliberately shaped: demand is moving to large
sizes and self-watering, while supply piles into 4-6 inch. If the pipeline stops
finding that, something in the chain has broken.
"""

import json
from pathlib import Path

import pytest

from ofinder.cli import main

ROOT = Path(__file__).resolve().parent.parent
KEYWORDS = ROOT / "samples" / "sample_keywords_ceramic_flower_pots.csv"
PRODUCTS = ROOT / "samples" / "sample_amazon_ceramic_flower_pots.csv"
TAXONOMY = ROOT / "taxonomies" / "ceramic-flower-pots.json"
CATEGORY = "ceramic-flower-pots"


@pytest.fixture
def workspace(tmp_path, capsys):
    ws = str(tmp_path / "ws.db")
    base = ["--workspace", ws]
    assert main([*base, "ingest-keywords", CATEGORY, str(KEYWORDS)]) == 0
    assert main([*base, "ingest-products", CATEGORY, str(PRODUCTS)]) == 0
    assert main([*base, "tag", CATEGORY, "--taxonomy", str(TAXONOMY)]) == 0
    capsys.readouterr()
    return ws, base


def _gaps(workspace, capsys) -> dict:
    ws, base = workspace
    assert main([*base, "gaps", CATEGORY, "--taxonomy", str(TAXONOMY), "--json"]) == 0
    return {g["slug"]: g for g in json.loads(capsys.readouterr().out)}


def test_ingest_tag_and_score_runs_clean(workspace, capsys):
    gaps = _gaps(workspace, capsys)
    assert len(gaps) > 20
    assert all(0 <= g["score"] <= 100 for g in gaps.values())


def test_crowded_small_sizes_score_below_thin_large_sizes(workspace, capsys):
    gaps = _gaps(workspace, capsys)
    assert gaps["size-12in"]["score"] > gaps["size-4in"]["score"]
    assert gaps["size-4in"]["supply"] > gaps["size-12in"]["supply"]


def test_the_planted_feature_gap_surfaces_at_the_top(workspace, capsys):
    gaps = _gaps(workspace, capsys)
    top = max(gaps.values(), key=lambda g: g["score"])
    assert top["slug"] == "self-watering"
    assert top["supply"] == 1


def test_every_size_rung_with_demand_is_scored(workspace, capsys):
    gaps = _gaps(workspace, capsys)
    sized = {g["size_bucket"] for g in gaps.values() if g["kind"] == "size"}
    # The sample keyword set covers these rungs; all should come through.
    assert {3.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0} <= sized


def test_brief_is_written_with_evidence_and_confidence(workspace, tmp_path, capsys):
    ws, base = workspace
    out = tmp_path / "brief.md"
    assert main([*base, "brief", CATEGORY, "--taxonomy", str(TAXONOMY), "-o", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "Opportunity brief" in text
    assert "Demand evidence" in text and "Supply evidence" in text
    assert "Confidence:" in text
    # Evidence must link back to real listings, not just assert a number.
    assert "amazon.in/dp/B0SAMP" in text


def test_gaps_before_tagging_fails_loudly(tmp_path, capsys):
    base = ["--workspace", str(tmp_path / "empty.db")]
    assert main([*base, "ingest-keywords", CATEGORY, str(KEYWORDS)]) == 0
    assert main([*base, "gaps", CATEGORY, "--taxonomy", str(TAXONOMY)]) == 1
    assert "ofinder tag" in capsys.readouterr().err

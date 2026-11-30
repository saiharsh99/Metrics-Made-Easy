"""Scoring tests.

These guard the two decisions most likely to be broken by a later refactor:
windows come from the data (not the calendar), and size supply is counted from
measured size (not text matching).
"""

import pytest

from ofinder import db
from ofinder.analysis.gap import GROWTH_CAP, compute_gaps, tag_category
from ofinder.ingest import KeywordRecord, ProductRecord, save_keywords, save_products
from ofinder.taxonomy import Attribute, Taxonomy

CAPTURED = "2026-11-01T00:00:00+00:00"

TAXONOMY = Taxonomy(
    category_slug="pots",
    category_name="Pots",
    attributes=[
        Attribute("size-6in", '6" pot', "size", ["6 inch", "15 cm"], size_bucket=6.0),
        Attribute("size-12in", '12" pot', "size", ["12 inch", "30 cm"], size_bucket=12.0),
        Attribute("self-watering", "Self-watering", "feature", ["self watering"]),
    ],
)

# 24 months, oldest first.
MONTHS = [f"2025-{m:02d}" for m in range(1, 13)] + [f"2026-{m:02d}" for m in range(1, 13)]


def _months(prior: int, recent: int) -> dict[str, int]:
    return {m: (prior if i < 12 else recent) for i, m in enumerate(MONTHS)}


@pytest.fixture
def ws(tmp_path):
    """(connection, category_id) for a workspace with 24 months of demand."""
    conn = db.connect(tmp_path / "t.db")
    cat = db.upsert_category(conn, "pots", "Pots", "IN", "INR")
    save_keywords(
        conn,
        cat,
        [
            KeywordRecord("6 inch ceramic pot", _months(100, 100), "test", CAPTURED),
            KeywordRecord("12 inch ceramic pot", _months(100, 200), "test", CAPTURED),
            KeywordRecord("self watering pot", _months(50, 150), "test", CAPTURED),
        ],
    )
    return conn, cat


def _product(asin, title, size, bullets=()):
    return ProductRecord(
        asin=asin, title=title, source="test", captured_at=CAPTURED,
        size_value=size, size_unit="in", size_label=f"{size} inch", bullets=list(bullets),
    )


def _gaps(ws, products):
    conn, cat = ws
    save_products(conn, cat, products)
    tag_category(conn, cat, TAXONOMY)
    return {g.slug: g for g in compute_gaps(conn, cat, TAXONOMY)}


def test_growth_compares_the_two_12_month_windows(ws):
    gaps = _gaps(ws, [_product("A1", "6 inch pot", 6.0)])
    assert gaps["size-6in"].growth == 1.0      # 100 -> 100
    assert gaps["size-12in"].growth == 2.0     # 100 -> 200
    assert gaps["size-6in"].demand_recent == 1200


def test_size_supply_is_counted_from_measured_size_not_title_text(ws):
    # Title says nothing about size; the parsed size is what should count.
    gaps = _gaps(ws, [_product("A1", "Plain ceramic planter, no size in title", 12.0)])
    assert gaps["size-12in"].supply == 1
    assert gaps["size-6in"].supply == 0


def test_a_metric_listing_competes_with_an_inch_search(ws):
    gaps = _gaps(ws, [_product("A1", "Ceramic planter 30 cm", 11.81)])
    assert gaps["size-12in"].supply == 1


def test_bulk_supply_lowers_the_score_for_the_same_demand(ws):
    crowded = _gaps(ws, [_product(f"B{i}", "6 inch pot", 6.0) for i in range(20)])
    ws[0].execute("DELETE FROM product")
    ws[0].commit()
    thin = _gaps(ws, [_product("C1", "6 inch pot", 6.0)])
    assert crowded["size-6in"].raw < thin["size-6in"].raw


def test_feature_claim_in_bullets_alone_still_counts_as_supply(ws):
    gaps = _gaps(
        ws,
        [_product("A1", "Ceramic planter", 6.0, bullets=["Self watering reservoir inside"])],
    )
    assert gaps["self-watering"].supply == 1


def test_attributes_with_no_current_demand_are_dropped(ws):
    # Nothing searches for the self-watering attribute in the recent window.
    ws[0].execute(
        """UPDATE keyword_volume SET searches = 0 WHERE keyword_id =
           (SELECT id FROM keyword WHERE phrase = 'self watering pot')"""
    )
    ws[0].commit()
    gaps = _gaps(ws, [_product("A1", "6 inch pot", 6.0)])
    assert "self-watering" not in gaps


def test_growth_is_capped_when_there_is_no_prior_year(ws):
    ws[0].execute(
        """DELETE FROM keyword_volume WHERE month < '2026-01' AND keyword_id =
           (SELECT id FROM keyword WHERE phrase = 'self watering pot')"""
    )
    ws[0].commit()
    gaps = _gaps(ws, [_product("A1", "6 inch pot", 6.0)])
    assert gaps["self-watering"].growth == GROWTH_CAP
    assert gaps["self-watering"].demand_prior == 0


def test_scores_are_rescaled_so_the_top_attribute_is_100(ws):
    gaps = _gaps(ws, [_product("A1", "6 inch pot", 6.0)])
    assert max(g.score for g in gaps.values()) == 100.0


def test_tagging_is_idempotent(ws):
    first = _gaps(ws, [_product("A1", "6 inch pot", 6.0)])
    tag_category(ws[0], ws[1], TAXONOMY)
    second = {g.slug: g for g in compute_gaps(ws[0], ws[1], TAXONOMY)}
    assert {s: g.raw for s, g in first.items()} == {s: g.raw for s, g in second.items()}

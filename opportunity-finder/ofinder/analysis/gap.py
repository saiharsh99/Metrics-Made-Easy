"""Analysis 1: the Google x Amazon demand-supply gap.

For each attribute in the taxonomy:

    demand  = searches in the most recent 12 months of data
    growth  = recent 12 months / the 12 months before them
    supply  = SKUs in the Amazon read that credibly claim the attribute
    raw     = growth * demand / (supply + 1)

`score` is `raw` rescaled 0-100 within the category, because the raw number has
no meaning on its own - only the ranking against its own category does.

Two details that decide whether the output is honest:

1. Windows come from the data, not the calendar. Keyword Planner runs one to two
   months behind, so anchoring on today would compare a partial month against a
   complete one and manufacture a decline in every attribute.

2. For size attributes, supply is counted from the normalised size of each SKU,
   not from text matching. A listing titled '6 inch pot (set of 2)' competes at
   6 inches whether or not the phrase survives tokenisation.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from ..extract import CREDIBLE_CLAIM_THRESHOLD, claim_strength, extract
from ..sizes import nearest_bucket
from ..taxonomy import Taxonomy
from .confidence import Confidence, assess

# A brand-new query with no prior-year baseline would otherwise divide by zero
# and dominate every ranking. Cap it: fast growth, not infinite growth.
GROWTH_CAP = 5.0
WINDOW = 12


def tag_category(
    conn: sqlite3.Connection, category_id: int, taxonomy: Taxonomy, use_llm: bool = False
) -> dict:
    """Tag every keyword and product against the taxonomy. Idempotent."""
    # Attributes first, so the join tables have something to point at.
    conn.executemany(
        """INSERT INTO attribute (category_id, slug, label, kind) VALUES (?, ?, ?, ?)
           ON CONFLICT(category_id, slug) DO UPDATE SET
               label = excluded.label, kind = excluded.kind""",
        [(category_id, a.slug, a.label, a.kind) for a in taxonomy.attributes],
    )
    attr_ids = {
        r["slug"]: r["id"]
        for r in conn.execute(
            "SELECT id, slug FROM attribute WHERE category_id = ?", (category_id,)
        )
    }

    keywords = conn.execute(
        "SELECT id, phrase FROM keyword WHERE category_id = ?", (category_id,)
    ).fetchall()
    kw_result = extract(taxonomy, [k["phrase"] for k in keywords], use_llm=use_llm)
    conn.execute(
        """DELETE FROM keyword_attribute WHERE keyword_id IN
           (SELECT id FROM keyword WHERE category_id = ?)""",
        (category_id,),
    )
    conn.executemany(
        """INSERT OR REPLACE INTO keyword_attribute
           (keyword_id, attribute_id, matched_on, extractor) VALUES (?, ?, ?, ?)""",
        [
            (k["id"], attr_ids[m.attribute_slug], m.matched_on, m.extractor)
            for k in keywords
            for m in kw_result.matches.get(k["phrase"], [])
        ],
    )

    products = conn.execute(
        "SELECT id, title, bullets FROM product WHERE category_id = ?", (category_id,)
    ).fetchall()
    conn.execute(
        """DELETE FROM product_attribute WHERE product_id IN
           (SELECT id FROM product WHERE category_id = ?)""",
        (category_id,),
    )
    rows = []
    for p in products:
        for field_name, text in (("title", p["title"]), ("bullets", p["bullets"] or "")):
            if not text:
                continue
            for m in extract(taxonomy, [text]).matches.get(text, []):
                rows.append(
                    (
                        p["id"], attr_ids[m.attribute_slug], field_name, m.hits,
                        claim_strength(field_name, m.hits), m.matched_on, m.extractor,
                    )
                )
    conn.executemany(
        """INSERT OR REPLACE INTO product_attribute
           (product_id, attribute_id, field, hits, strength, matched_on, extractor)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )
    conn.commit()
    return {
        "keywords_tagged": sum(1 for k in keywords if kw_result.matches.get(k["phrase"])),
        "keywords_unmapped": kw_result.unmapped,
        "products_tagged": len({r[0] for r in rows}),
        "suggestions": kw_result.suggestions,
    }


@dataclass
class AttributeGap:
    slug: str
    label: str
    kind: str
    demand_recent: int
    demand_prior: int
    growth: float
    supply: int
    catalogue_size: int
    raw: float
    score: float = 0.0
    keyword_count: int = 0
    months_covered: int = 0
    confidence: Confidence | None = None
    top_keywords: list[tuple[str, int]] = field(default_factory=list)
    competitors: list[dict] = field(default_factory=list)
    price_band: tuple[float, float] | None = None
    size_bucket: float | None = None

    @property
    def supply_share(self) -> float:
        return self.supply / self.catalogue_size if self.catalogue_size else 0.0


def _windows(conn: sqlite3.Connection, category_id: int) -> tuple[list[str], list[str]]:
    months = [
        r["month"]
        for r in conn.execute(
            """SELECT DISTINCT month FROM keyword_volume
               WHERE keyword_id IN (SELECT id FROM keyword WHERE category_id = ?)
               ORDER BY month DESC""",
            (category_id,),
        )
    ]
    return months[:WINDOW], months[WINDOW : WINDOW * 2]


def compute_gaps(
    conn: sqlite3.Connection, category_id: int, taxonomy: Taxonomy
) -> list[AttributeGap]:
    recent_months, prior_months = _windows(conn, category_id)
    if not recent_months:
        return []

    catalogue_size = conn.execute(
        "SELECT COUNT(*) AS n FROM product WHERE category_id = ?", (category_id,)
    ).fetchone()["n"]
    newest_capture = conn.execute(
        "SELECT MAX(captured_at) AS c FROM product WHERE category_id = ?", (category_id,)
    ).fetchone()["c"]
    imprecise = conn.execute(
        """SELECT COUNT(*) AS n FROM product
           WHERE category_id = ? AND size_value IS NOT NULL
             AND (size_label IS NULL OR size_label NOT GLOB '*[0-9]*')""",
        (category_id,),
    ).fetchone()["n"]

    gaps: list[AttributeGap] = []
    for attr in taxonomy.attributes:
        row = conn.execute(
            "SELECT id FROM attribute WHERE category_id = ? AND slug = ?",
            (category_id, attr.slug),
        ).fetchone()
        if row is None:
            continue
        attr_id = row["id"]

        def window_volume(months: list[str]) -> int:
            if not months:
                return 0
            marks = ",".join("?" * len(months))
            return (
                conn.execute(
                    f"""SELECT COALESCE(SUM(v.searches), 0) AS s
                        FROM keyword_volume v
                        JOIN keyword_attribute ka ON ka.keyword_id = v.keyword_id
                        WHERE ka.attribute_id = ? AND v.month IN ({marks})""",
                    (attr_id, *months),
                ).fetchone()["s"]
                or 0
            )

        demand_recent, demand_prior = window_volume(recent_months), window_volume(prior_months)
        if demand_recent == 0:
            continue  # no measured demand in the current window: nothing to rank

        keyword_rows = conn.execute(
            f"""SELECT k.phrase AS phrase, COALESCE(SUM(v.searches), 0) AS vol
                FROM keyword k
                JOIN keyword_attribute ka ON ka.keyword_id = k.id
                LEFT JOIN keyword_volume v
                     ON v.keyword_id = k.id AND v.month IN ({",".join("?" * len(recent_months))})
                WHERE ka.attribute_id = ?
                GROUP BY k.id ORDER BY vol DESC""",
            (*recent_months, attr_id),
        ).fetchall()

        # Supply. Size attributes count by measured size; everything else by claim.
        if attr.kind == "size" and attr.size_bucket is not None:
            sized = conn.execute(
                "SELECT id, brand, title, price_inr, url, size_value FROM product "
                "WHERE category_id = ? AND size_value IS NOT NULL",
                (category_id,),
            ).fetchall()
            claimants = [
                p for p in sized if nearest_bucket(p["size_value"]) == attr.size_bucket
            ]
        else:
            claimants = conn.execute(
                """SELECT p.id, p.brand, p.title, p.price_inr, p.url, p.size_value,
                          MAX(pa.strength) AS strength
                   FROM product p
                   JOIN product_attribute pa ON pa.product_id = p.id
                   WHERE p.category_id = ? AND pa.attribute_id = ?
                   GROUP BY p.id HAVING strength >= ?""",
                (category_id, attr_id, CREDIBLE_CLAIM_THRESHOLD),
            ).fetchall()

        supply = len(claimants)
        growth = (
            min(demand_recent / demand_prior, GROWTH_CAP) if demand_prior else GROWTH_CAP
        )
        prices = sorted(p["price_inr"] for p in claimants if p["price_inr"])

        gaps.append(
            AttributeGap(
                slug=attr.slug,
                label=attr.label,
                kind=attr.kind,
                demand_recent=demand_recent,
                demand_prior=demand_prior,
                growth=round(growth, 2),
                supply=supply,
                catalogue_size=catalogue_size,
                raw=growth * demand_recent / (supply + 1),
                keyword_count=len(keyword_rows),
                months_covered=len(recent_months) + len(prior_months),
                top_keywords=[(r["phrase"], r["vol"]) for r in keyword_rows[:5]],
                competitors=[
                    {
                        "brand": p["brand"],
                        "title": p["title"],
                        "price_inr": p["price_inr"],
                        "url": p["url"],
                    }
                    for p in claimants[:5]
                ],
                price_band=(prices[0], prices[-1]) if prices else None,
                size_bucket=attr.size_bucket,
                confidence=assess(
                    months_covered=len(recent_months) + len(prior_months),
                    keyword_count=len(keyword_rows),
                    catalogue_size=catalogue_size,
                    catalogue_captured_at=newest_capture,
                    imprecise_sizes=imprecise if attr.kind == "size" else 0,
                    llm_mapped=sum(
                        1
                        for r in conn.execute(
                            "SELECT extractor FROM keyword_attribute WHERE attribute_id = ?",
                            (attr_id,),
                        )
                        if r["extractor"] == "llm"
                    ),
                ),
            )
        )

    top = max((g.raw for g in gaps), default=0.0)
    for g in gaps:
        g.score = round(100 * g.raw / top, 1) if top else 0.0
    gaps.sort(key=lambda g: g.raw, reverse=True)
    return gaps

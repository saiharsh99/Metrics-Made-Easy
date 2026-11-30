"""Ingestion records and persistence.

Every adapter - CSV today, DataForSEO and PA-API when keys exist - returns these
two record types, so the analysis layer never knows where the data came from.
Each record carries its own provenance (source, captured_at, source_ref) because
a brief has to be able to say where a number came from and how old it is.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field


@dataclass
class KeywordRecord:
    phrase: str
    volumes: dict[str, int]  # 'YYYY-MM' -> searches
    source: str
    captured_at: str
    source_ref: str | None = None


@dataclass
class ProductRecord:
    asin: str
    title: str
    source: str
    captured_at: str
    brand: str | None = None
    bullets: list[str] = field(default_factory=list)
    price_inr: float | None = None
    pack_count: float | None = None
    size_value: float | None = None
    size_unit: str | None = None
    size_label: str | None = None
    rating: float | None = None
    review_count: int | None = None
    bsr: int | None = None
    url: str | None = None
    source_ref: str | None = None


def save_keywords(
    conn: sqlite3.Connection, category_id: int, records: list[KeywordRecord]
) -> int:
    for rec in records:
        cur = conn.execute(
            """INSERT INTO keyword (category_id, phrase, source, captured_at, source_ref)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(category_id, phrase) DO UPDATE SET
                   source = excluded.source,
                   captured_at = excluded.captured_at,
                   source_ref = excluded.source_ref""",
            (category_id, rec.phrase.strip().lower(), rec.source, rec.captured_at, rec.source_ref),
        )
        kw_id = cur.lastrowid
        if not kw_id:  # the row already existed, so lastrowid is not ours
            kw_id = conn.execute(
                "SELECT id FROM keyword WHERE category_id = ? AND phrase = ?",
                (category_id, rec.phrase.strip().lower()),
            ).fetchone()["id"]
        conn.executemany(
            """INSERT INTO keyword_volume (keyword_id, month, searches) VALUES (?, ?, ?)
               ON CONFLICT(keyword_id, month) DO UPDATE SET searches = excluded.searches""",
            [(kw_id, month, int(v)) for month, v in sorted(rec.volumes.items())],
        )
    conn.commit()
    return len(records)


def save_products(
    conn: sqlite3.Connection, category_id: int, records: list[ProductRecord]
) -> int:
    conn.executemany(
        """INSERT INTO product (category_id, asin, brand, title, bullets, price_inr,
                                pack_count, size_value, size_unit, size_label, rating,
                                review_count, bsr, url, source, captured_at, source_ref)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(category_id, asin) DO UPDATE SET
               brand = excluded.brand, title = excluded.title, bullets = excluded.bullets,
               price_inr = excluded.price_inr, pack_count = excluded.pack_count,
               size_value = excluded.size_value, size_unit = excluded.size_unit,
               size_label = excluded.size_label, rating = excluded.rating,
               review_count = excluded.review_count, bsr = excluded.bsr, url = excluded.url,
               source = excluded.source, captured_at = excluded.captured_at,
               source_ref = excluded.source_ref""",
        [
            (
                category_id, r.asin.strip().upper(), r.brand, r.title,
                "\n".join(r.bullets), r.price_inr, r.pack_count, r.size_value,
                r.size_unit, r.size_label, r.rating, r.review_count, r.bsr, r.url,
                r.source, r.captured_at, r.source_ref,
            )
            for r in records
        ],
    )
    conn.commit()
    return len(records)

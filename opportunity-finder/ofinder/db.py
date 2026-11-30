"""SQLite storage. Stdlib only, single file per workspace."""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS category (
    id            INTEGER PRIMARY KEY,
    slug          TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    geo           TEXT NOT NULL DEFAULT 'IN',
    currency      TEXT NOT NULL DEFAULT 'INR',
    created_at    TEXT NOT NULL
);

-- One row per keyword per category.
CREATE TABLE IF NOT EXISTS keyword (
    id            INTEGER PRIMARY KEY,
    category_id   INTEGER NOT NULL REFERENCES category(id) ON DELETE CASCADE,
    phrase        TEXT NOT NULL,
    source        TEXT NOT NULL,          -- adapter name, e.g. 'keyword_csv'
    captured_at   TEXT NOT NULL,
    source_ref    TEXT,                   -- file path / API request id
    UNIQUE (category_id, phrase)
);

-- Monthly search volume. 24 rows per keyword for a full Phase 1 read.
CREATE TABLE IF NOT EXISTS keyword_volume (
    keyword_id    INTEGER NOT NULL REFERENCES keyword(id) ON DELETE CASCADE,
    month         TEXT NOT NULL,          -- 'YYYY-MM'
    searches      INTEGER NOT NULL,
    PRIMARY KEY (keyword_id, month)
);

-- One row per Amazon.in SKU (ASIN) per category.
CREATE TABLE IF NOT EXISTS product (
    id            INTEGER PRIMARY KEY,
    category_id   INTEGER NOT NULL REFERENCES category(id) ON DELETE CASCADE,
    asin          TEXT NOT NULL,
    brand         TEXT,
    title         TEXT NOT NULL,
    bullets       TEXT,                   -- newline-joined
    price_inr     REAL,
    pack_count    REAL,                   -- units in pack (1 for a single pot)
    size_value    REAL,                   -- normalised size, in size_unit
    size_unit     TEXT,                   -- 'in' for pots, 'g'/'ml' for consumables
    size_label    TEXT,                   -- raw size text as listed, e.g. '6 inch'
    rating        REAL,
    review_count  INTEGER,
    bsr           INTEGER,
    url           TEXT,
    source        TEXT NOT NULL,
    captured_at   TEXT NOT NULL,
    source_ref    TEXT,
    UNIQUE (category_id, asin)
);

-- Shared vocabulary. Every keyword and product claim lands here.
CREATE TABLE IF NOT EXISTS attribute (
    id            INTEGER PRIMARY KEY,
    category_id   INTEGER NOT NULL REFERENCES category(id) ON DELETE CASCADE,
    slug          TEXT NOT NULL,
    label         TEXT NOT NULL,
    kind          TEXT NOT NULL,          -- problem|benefit|ingredient|feature|occasion
    UNIQUE (category_id, slug)
);

CREATE TABLE IF NOT EXISTS keyword_attribute (
    keyword_id    INTEGER NOT NULL REFERENCES keyword(id) ON DELETE CASCADE,
    attribute_id  INTEGER NOT NULL REFERENCES attribute(id) ON DELETE CASCADE,
    matched_on    TEXT NOT NULL,          -- the surface form that matched
    extractor     TEXT NOT NULL,          -- 'lexicon' | 'llm'
    PRIMARY KEY (keyword_id, attribute_id)
);

-- A product "claims" an attribute. strength distinguishes a title claim
-- (front-of-pack, strong) from a buried bullet mention (weak).
CREATE TABLE IF NOT EXISTS product_attribute (
    product_id    INTEGER NOT NULL REFERENCES product(id) ON DELETE CASCADE,
    attribute_id  INTEGER NOT NULL REFERENCES attribute(id) ON DELETE CASCADE,
    field         TEXT NOT NULL,          -- 'title' | 'bullets'
    hits          INTEGER NOT NULL DEFAULT 1,
    strength      REAL NOT NULL,          -- 0..1
    matched_on    TEXT NOT NULL,
    extractor     TEXT NOT NULL,
    PRIMARY KEY (product_id, attribute_id, field)
);

CREATE INDEX IF NOT EXISTS idx_kw_cat ON keyword(category_id);
CREATE INDEX IF NOT EXISTS idx_pr_cat ON product(category_id);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def get_category_id(conn: sqlite3.Connection, slug: str) -> int:
    row = conn.execute("SELECT id FROM category WHERE slug = ?", (slug,)).fetchone()
    if row is None:
        raise LookupError(
            f"category {slug!r} not in workspace. Run `ofinder ingest-keywords` first."
        )
    return int(row["id"])


def upsert_category(
    conn: sqlite3.Connection, slug: str, name: str | None, geo: str, currency: str
) -> int:
    from datetime import datetime, timezone

    conn.execute(
        """INSERT INTO category (slug, name, geo, currency, created_at)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(slug) DO UPDATE SET name = excluded.name""",
        (
            slug,
            name or slug.replace("-", " ").title(),
            geo,
            currency,
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
        ),
    )
    conn.commit()
    return get_category_id(conn, slug)

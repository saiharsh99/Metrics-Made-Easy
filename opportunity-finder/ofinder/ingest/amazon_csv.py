"""Amazon.in catalogue CSV adapter.

Expected columns (case-insensitive, extras ignored, only asin and title required):

    asin, brand, title, bullets, price_inr, pack_count, size_label,
    rating, review_count, bsr, url

`bullets` holds the listing's bullet points separated by '|' or newlines.
Size is taken from `size_label` if present, otherwise parsed out of the title -
Indian pot listings put it there far more often than in a structured field.
"""

from __future__ import annotations

import csv
import re
from datetime import datetime, timezone
from pathlib import Path

from ..sizes import parse_size
from .base import ProductRecord

_PACK = re.compile(
    r"(?:pack\s*of\s*(\d+)|set\s*of\s*(\d+)|(\d+)\s*(?:pcs?|pieces?)\b)", re.I
)


def _num(cell: str | None) -> float | None:
    """First number in the cell. Tolerates '\u20b91,249.00', 'Rs. 1,249', '4.3 out of 5'."""
    if not cell:
        return None
    m = re.search(r"\d[\d,]*(?:\.\d+)?", cell)
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def _pack_count(*texts: str | None) -> float | None:
    for text in texts:
        if not text:
            continue
        m = _PACK.search(text)
        if m:
            return float(next(g for g in m.groups() if g))
    return None


def read(path: str | Path, captured_at: str | None = None) -> list[ProductRecord]:
    path = Path(path)
    captured_at = captured_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    records: list[ProductRecord] = []

    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            return []
        fields = {(f or "").strip().lower(): (f or "") for f in reader.fieldnames}

        def get(row: dict, *names: str) -> str | None:
            for n in names:
                if n in fields:
                    v = row.get(fields[n])
                    if v is not None and str(v).strip():
                        return str(v).strip()
            return None

        for row in reader:
            asin, title = get(row, "asin"), get(row, "title", "name", "product_title")
            if not asin or not title:
                continue
            raw_bullets = get(row, "bullets", "features", "bullet_points") or ""
            bullets = [b.strip() for b in re.split(r"\||\n", raw_bullets) if b.strip()]

            size_label = get(row, "size_label", "size")
            parsed = parse_size(size_label) or parse_size(title)

            records.append(
                ProductRecord(
                    asin=asin,
                    title=title,
                    brand=get(row, "brand"),
                    bullets=bullets,
                    price_inr=_num(get(row, "price_inr", "price", "selling_price")),
                    pack_count=_num(get(row, "pack_count")) or _pack_count(title, raw_bullets) or 1.0,
                    size_value=parsed.inches if parsed else None,
                    size_unit="in" if parsed else None,
                    size_label=size_label or (parsed.label if parsed else None),
                    rating=_num(get(row, "rating", "stars")),
                    review_count=int(_num(get(row, "review_count", "reviews", "ratings_count")) or 0)
                    or None,
                    bsr=int(_num(get(row, "bsr", "best_seller_rank")) or 0) or None,
                    url=get(row, "url", "link")
                    or f"https://www.amazon.in/dp/{asin.strip().upper()}",
                    source="amazon_csv",
                    captured_at=captured_at,
                    source_ref=str(path),
                )
            )
    return records

"""Category taxonomy: the shared vocabulary every source gets tagged against.

A taxonomy is a JSON file per category. Attributes are hand-seeded once, then
extended as extraction surfaces terms that don't map (see `ofinder unmapped`).
Size attributes are generated from the size ladder rather than hand-written, so
every rung on the ladder is always covered.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .sizes import SIZE_LADDER_IN, bucket_label

KINDS = ("problem", "benefit", "ingredient", "feature", "occasion", "size")


@dataclass
class Attribute:
    slug: str
    label: str
    kind: str
    terms: list[str] = field(default_factory=list)
    size_bucket: float | None = None
    _patterns: list[tuple[re.Pattern[str], str]] = field(
        default_factory=list, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"{self.slug}: unknown kind {self.kind!r}, expected one of {KINDS}")
        if not self.terms:
            raise ValueError(f"{self.slug}: needs at least one term to match on")
        self._patterns = [
            (re.compile(rf"(?<![\w-]){re.escape(t.lower())}(?![\w-])"), t) for t in self.terms
        ]

    def match(self, text: str) -> tuple[str, int] | None:
        """Return (surface form, hit count) for the first term that matches."""
        low = text.lower()
        for pattern, term in self._patterns:
            hits = len(pattern.findall(low))
            if hits:
                return term, hits
        return None


@dataclass
class Taxonomy:
    category_slug: str
    category_name: str
    attributes: list[Attribute]

    def by_slug(self, slug: str) -> Attribute:
        for a in self.attributes:
            if a.slug == slug:
                return a
        raise KeyError(slug)

    def of_kind(self, kind: str) -> list[Attribute]:
        return [a for a in self.attributes if a.kind == kind]


def size_attributes(unit_words: tuple[str, ...] = ("inch", "inches", 'in', '"')) -> list[Attribute]:
    """One attribute per rung of the size ladder, with the surface forms Indian
    listings and searches actually use: inches, quoted inches, and centimetres."""
    out: list[Attribute] = []
    for bucket in SIZE_LADDER_IN:
        n = int(bucket) if bucket == int(bucket) else bucket
        cm = round(bucket * 2.54)
        terms = [f"{n} inch", f"{n} inches", f"{n}inch", f'{n}"', f"{n} in", f"{cm} cm"]
        out.append(
            Attribute(
                slug=f"size-{str(n).replace('.', '-')}in",
                label=f"{bucket_label(bucket)} pot",
                kind="size",
                terms=terms,
                size_bucket=float(bucket),
            )
        )
    return out


def load(path: str | Path) -> Taxonomy:
    raw = json.loads(Path(path).read_text())
    attrs = [
        Attribute(
            slug=a["slug"],
            label=a["label"],
            kind=a["kind"],
            terms=a["terms"],
            size_bucket=a.get("size_bucket"),
        )
        for a in raw["attributes"]
    ]
    if raw.get("generate_size_attributes"):
        existing = {a.slug for a in attrs}
        attrs += [a for a in size_attributes() if a.slug not in existing]
    slugs = [a.slug for a in attrs]
    dupes = {s for s in slugs if slugs.count(s) > 1}
    if dupes:
        raise ValueError(f"duplicate attribute slugs in taxonomy: {sorted(dupes)}")
    return Taxonomy(
        category_slug=raw["category_slug"],
        category_name=raw.get("category_name", raw["category_slug"]),
        attributes=attrs,
    )

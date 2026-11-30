"""Attribute extraction.

Two extractors, used in sequence:

  lexicon  - deterministic term matching against the taxonomy. Free, repeatable,
             and handles the bulk of the work (sizes, materials, named features).
  llm      - optional. Only sees the phrases the lexicon could not place, maps
             them to existing taxonomy attributes, and flags terms that deserve a
             new attribute. Needs ANTHROPIC_API_KEY; skipped silently without it.

Lexicon-first matters for more than cost: a demand-supply gap score has to be
reproducible, and a run that re-classifies the same keyword differently next
month produces a gap that isn't there.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

from .taxonomy import Attribute, Taxonomy

# Bulk classification of short phrases. Override if you want to trade accuracy
# for cost on a large catalogue.
LLM_MODEL = os.environ.get("OFINDER_LLM_MODEL", "claude-opus-5-5")
LLM_BATCH_SIZE = 40


@dataclass(frozen=True)
class Match:
    attribute_slug: str
    matched_on: str
    hits: int
    extractor: str


@dataclass
class ExtractionResult:
    matches: dict[str, list[Match]]  # text -> matches
    unmapped: list[str]              # text the lexicon placed nowhere
    suggestions: list[dict]          # LLM proposals for new attributes


def lexicon_matches(taxonomy: Taxonomy, text: str) -> list[Match]:
    out: list[Match] = []
    for attr in taxonomy.attributes:
        hit = attr.match(text)
        if hit:
            term, count = hit
            out.append(Match(attr.slug, term, count, "lexicon"))
    return out


def extract(
    taxonomy: Taxonomy, texts: list[str], use_llm: bool = False
) -> ExtractionResult:
    matches: dict[str, list[Match]] = {}
    unmapped: list[str] = []

    for text in texts:
        found = lexicon_matches(taxonomy, text)
        matches[text] = found
        if not found:
            unmapped.append(text)

    suggestions: list[dict] = []
    if use_llm and unmapped:
        llm_found, suggestions = llm_extract(taxonomy, unmapped)
        for text, found in llm_found.items():
            matches[text] = matches.get(text, []) + found
        unmapped = [t for t in unmapped if not matches.get(t)]

    return ExtractionResult(matches=matches, unmapped=unmapped, suggestions=suggestions)


# ---------------------------------------------------------------- LLM extractor

_SYSTEM = """You map Indian e-commerce search phrases and product copy onto a \
fixed attribute taxonomy for a consumer category.

Rules:
- Only use attribute slugs from the provided taxonomy. Never invent a slug.
- A phrase may map to several attributes, or to none.
- Map on meaning, not string overlap: "pot that doesn't leak water on my floor" \
maps to a drainage/saucer attribute even with no shared words.
- If a phrase expresses something real that the taxonomy has no slug for, leave \
its attribute list empty and add an entry to `suggested_attributes` instead.
- Be conservative. A wrong mapping inflates a demand-supply gap that isn't there."""


def _schema_models():
    """Imported lazily so the package works without the anthropic SDK installed."""
    from pydantic import BaseModel

    class PhraseMapping(BaseModel):
        phrase: str
        attribute_slugs: list[str]

    class SuggestedAttribute(BaseModel):
        label: str
        kind: str
        example_phrases: list[str]

    class Extraction(BaseModel):
        mappings: list[PhraseMapping]
        suggested_attributes: list[SuggestedAttribute]

    return Extraction


def llm_extract(
    taxonomy: Taxonomy, texts: list[str]
) -> tuple[dict[str, list[Match]], list[dict]]:
    """Map leftover phrases with Claude. Returns ({} , []) if unavailable."""
    try:
        import anthropic
    except ImportError:
        return {}, []
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        return {}, []

    Extraction = _schema_models()
    client = anthropic.Anthropic()
    valid = {a.slug for a in taxonomy.attributes}
    catalogue = [
        {"slug": a.slug, "label": a.label, "kind": a.kind} for a in taxonomy.attributes
    ]

    found: dict[str, list[Match]] = {}
    suggestions: list[dict] = []

    for start in range(0, len(texts), LLM_BATCH_SIZE):
        batch = texts[start : start + LLM_BATCH_SIZE]
        response = client.messages.parse(
            model=LLM_MODEL,
            max_tokens=16000,
            system=_SYSTEM,
            output_config={"effort": "medium"},
            messages=[
                {
                    "role": "user",
                    "content": (
                        f"Category: {taxonomy.category_name}\n\n"
                        f"Taxonomy:\n{json.dumps(catalogue, indent=1)}\n\n"
                        f"Phrases:\n{json.dumps(batch, indent=1)}"
                    ),
                }
            ],
            output_format=Extraction,
        )
        if response.stop_reason == "refusal":
            continue
        parsed = response.parsed_output
        if parsed is None:
            continue
        for mapping in parsed.mappings:
            good = [s for s in mapping.attribute_slugs if s in valid]
            if good:
                found[mapping.phrase] = [
                    Match(slug, mapping.phrase, 1, "llm") for slug in good
                ]
        suggestions += [s.model_dump() for s in parsed.suggested_attributes]

    return found, suggestions


# ------------------------------------------------------------- claim strength

# A claim in the title is front-of-pack and the shopper sees it in search
# results; the same words buried in bullet four are not the same claim.
TITLE_STRENGTH = 1.0
BULLET_STRENGTH = 0.5
# Below this, a product is not counted as competing supply for the attribute.
CREDIBLE_CLAIM_THRESHOLD = 0.5


def claim_strength(field: str, hits: int) -> float:
    base = TITLE_STRENGTH if field == "title" else BULLET_STRENGTH
    # Repetition in bullets reads as emphasis, but caps at a title claim.
    return min(1.0, base + 0.1 * (hits - 1))

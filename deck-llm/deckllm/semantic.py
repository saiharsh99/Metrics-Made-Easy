"""Semantic layer: what the tables, metrics and terms mean, and how to sound.

Phase 1 retrieval is keyword overlap, which is enough for a few hundred
entries. Swap `retrieve` for embeddings once the layer grows."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

_WORD = re.compile(r"[a-z0-9]+")
_STOP = {"the", "a", "an", "of", "for", "and", "or", "by", "in", "on", "to", "with",
         "show", "me", "what", "how", "is", "are", "deck", "presentation", "slides"}


def _tokens(text: str) -> set[str]:
    out = set()
    for w in _WORD.findall(text.lower()):
        if w in _STOP:
            continue
        out.add(w)
        if len(w) > 3 and w.endswith("s"):
            out.add(w[:-1])  # crude singular
    return out


@dataclass
class SemanticLayer:
    business: dict = field(default_factory=dict)
    tone: dict = field(default_factory=dict)
    tables: list[dict] = field(default_factory=list)
    metrics: list[dict] = field(default_factory=list)
    glossary: list[dict] = field(default_factory=list)
    example_queries: list[dict] = field(default_factory=list)

    @classmethod
    def load(cls, path: str | Path) -> "SemanticLayer":
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls(**{k: data.get(k) or v for k, v in cls().__dict__.items()})

    def tone_for(self, audience: str) -> str:
        parts = [self.tone.get("default", "")]
        parts.append((self.tone.get("audiences") or {}).get(audience, ""))
        return "\n".join(p.strip() for p in parts if p)

    def retrieve(self, request: str, k: int = 6, examples_k: int = 3) -> "Context":
        q = _tokens(request)

        def score(item: dict, keys: tuple[str, ...]) -> int:
            text = " ".join(str(item.get(key, "")) for key in keys)
            text += " " + " ".join(item.get("synonyms", []) or [])
            return len(q & _tokens(text))

        def top(items, keys, n):
            ranked = sorted(items, key=lambda i: score(i, keys), reverse=True)
            return [i for i in ranked[:n] if score(i, keys) > 0]

        metrics = top(self.metrics, ("name", "description"), k)
        glossary = top(self.glossary, ("term", "definition"), k)
        examples = top(self.example_queries, ("question",), examples_k)
        # Small warehouses: send every table so SQL can join freely.
        tables = self.tables if len(self.tables) <= 8 else top(self.tables, ("name", "description"), 8)
        return Context(tables=tables, metrics=metrics, glossary=glossary, examples=examples)


@dataclass
class Context:
    tables: list[dict]
    metrics: list[dict]
    glossary: list[dict]
    examples: list[dict]

    def as_text(self) -> str:
        lines = ["## Tables"]
        for t in self.tables:
            lines.append(f"- {t['name']}: {t.get('description', '')}")
            for col, desc in (t.get("columns") or {}).items():
                lines.append(f"    - {col}: {desc}")
        if self.metrics:
            lines.append("## Metric definitions (use exactly these formulas)")
            for m in self.metrics:
                lines.append(f"- {m['name']} = {m['definition']}  -- {m.get('description', '')}")
        if self.glossary:
            lines.append("## Business glossary")
            for g in self.glossary:
                lines.append(f"- {g['term']}: {g['definition']}")
        if self.examples:
            lines.append("## Example queries")
            for e in self.examples:
                lines.append(f"- Q: {e['question']}\n  SQL: {' '.join(e['sql'].split())}")
        return "\n".join(lines)

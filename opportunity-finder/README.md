# Opportunity Finder — Phase 1

Finds demand–supply gaps in a consumer category by putting **Google search demand**
next to **Amazon.in supply**. India only. Built for running your own categories,
not as a multi-tenant product.

Seed category: **ceramic flower pots**, with the full size ladder (2″ to 24″) covered.

Picking this up from a previous session? Read [HANDOVER.md](HANDOVER.md) first — it has
the design decisions, what is left to do, and the one thing that will mislead you.

Phase 1 covers Analysis 1 of the five-platform exercise — the two platforms with
legitimate API access. Blinkit, Meta Ad Library and Reddit are Phases 2–3; see
[Roadmap](#roadmap).

## What it answers

> Which product attributes are people searching for more each year, that almost
> nothing on Amazon.in actually serves?

For every attribute in the category taxonomy — each pot size, each feature, each
occasion, each problem — it computes:

```
demand  = searches in the most recent 12 months of data
growth  = those 12 months ÷ the 12 months before them
supply  = SKUs in the catalogue read that credibly claim the attribute
score   = growth × demand ÷ (supply + 1), rescaled 0–100 within the category
```

and writes a brief per shortlisted attribute: the keywords behind the demand, the
listings you would be competing with, the price band, the suggested launch size,
and a confidence label with its reasons.

## Quick start

```bash
cd opportunity-finder
python3 -m ofinder.cli ingest-keywords ceramic-flower-pots samples/sample_keywords_ceramic_flower_pots.csv
```

```bash
python3 -m ofinder.cli ingest-products ceramic-flower-pots samples/sample_amazon_ceramic_flower_pots.csv
```

```bash
python3 -m ofinder.cli tag ceramic-flower-pots --show-unmapped
```

```bash
python3 -m ofinder.cli gaps ceramic-flower-pots
```

```bash
python3 -m ofinder.cli brief ceramic-flower-pots -o brief.md
```

No dependencies, no API key, Python 3.11+. Install as a command with
`pip install -e .` if you prefer `ofinder ...` to `python3 -m ofinder.cli ...`.

**The bundled sample data is invented.** It exists so the pipeline runs before you
have real data, and so the tests have something stable to assert on. It is shaped
to look like Indian ceramic-planter demand, but it is not market data. Regenerate
it with `python3 samples/generate_samples.py`.

## Getting real data

### Google — keyword demand

1. Google Ads → Tools → **Keyword Planner** → Search volume and forecasts.
2. Paste in your keyword list. Set **Location: India**, **Language: English**,
   **Date range: last 24 months**.
3. Download the **historical metrics** CSV (plan historical metrics, not the
   forecast). Both the UTF-16 TSV from the UI and the UTF-8 CSV from the API are
   accepted, as are headers written `Searches: Nov 2024` or `2024-11`.

Build the keyword list from modifiers, not just head terms — that is where the
gaps live: sizes (`12 inch ceramic planter`), features (`self watering`,
`with saucer`), occasions (`for office desk`), and problems in consumers' own
words (`leak proof`, `unbreakable`).

24 months matters. With fewer, the year-on-year comparison is guesswork and every
score drops to low confidence.

### Amazon.in — catalogue supply

A CSV with at least `asin` and `title`. Everything else is optional and improves
the output:

```csv
asin,brand,title,bullets,price_inr,size_label,rating,review_count,bsr,url
```

`bullets` are separated by `|` or newlines. Size is read from `size_label`, or
parsed out of the title — Indian pot listings put it there more often than in a
structured field. Inches, centimetres, millimetres, feet and `"` all normalise to
inches; `small`/`medium`/`large` are accepted but flagged as imprecise.

Aim for 100+ SKUs. Below 40 the supply count understates competition and
confidence drops.

## How the attribute taxonomy works

`taxonomies/ceramic-flower-pots.json` is the shared vocabulary. Every keyword and
every listing is tagged against it, which is what makes "growing demand" and
"thin supply" comparable at all.

Size attributes are **generated** from the ladder in `ofinder/sizes.py`, so every
rung is always covered without hand-writing 17 entries. Non-size attributes —
drainage, saucer, self-watering, hanging, handmade, breakage in transit, root rot
— are hand-seeded and extended as you go:

```bash
python3 -m ofinder.cli tag ceramic-flower-pots --show-unmapped
```

Anything it lists is demand the taxonomy cannot see. Add terms for it, or let
Claude map the leftovers:

```bash
ANTHROPIC_API_KEY=... python3 -m ofinder.cli tag ceramic-flower-pots --llm
```

The LLM only ever sees phrases the term lexicon could not place, and only maps
them onto existing slugs (it proposes new attributes rather than inventing them).
Lexicon-first is deliberate: a gap score has to be reproducible, and a run that
re-classifies the same keyword next month invents a trend that isn't there.

## Design decisions worth knowing

**Windows come from the data, not the calendar.** Keyword Planner runs one to two
months behind. Anchoring on today would compare a partial month against a complete
one and manufacture a decline in every attribute.

**Size supply is counted from measured size, not text matching.** A listing titled
`6 inch pot (set of 2)` competes at 6 inches whether or not the phrase survives
tokenisation, and a 15 cm listing competes with a 6 inch search.

**A title claim outranks a bullet claim.** Front-of-pack is what the shopper sees
in search results; the same words buried in bullet four are not the same claim.

**Growth is capped at 5×.** An attribute with no prior-year baseline would
otherwise divide by zero and dominate every ranking. The brief says when a figure
is capped rather than measured.

**Confidence is coarse on purpose** — three labels with reasons attached. A gap
computed off four keywords and eleven SKUs is a hint, not a finding, and a brief
that doesn't say so is worse than no brief.

**The score ranks within a category only.** It is rescaled so the top attribute is
100. Comparing a score across two categories means nothing.

## Layout

```
ofinder/
  db.py            SQLite schema: category, keyword, keyword_volume, product,
                   attribute, keyword_attribute, product_attribute
  sizes.py         size normalisation and the reported size ladder
  taxonomy.py      taxonomy loading; generated size attributes
  extract.py       lexicon matcher + optional Claude extractor; claim strength
  ingest/
    keyword_csv.py   Keyword Planner exports (wide, long, UTF-16 TSV, banded values)
    amazon_csv.py    Amazon.in catalogue CSV
    dataforseo.py    adapter interface for automated keyword data (not implemented)
    amazon_paapi.py  adapter interface for PA-API (not implemented — read first)
  analysis/
    gap.py           tagging and demand-supply scoring
    confidence.py    confidence labelling
  report.py        summary table, briefs, JSON
  cli.py
taxonomies/        one JSON per category
samples/           synthetic ceramic flower pot dataset + its generator
tests/             33 tests, no network, no API key
```

Every row carries its own `source`, `captured_at` and `source_ref`, so any figure
in a brief traces back to where it came from and how old it is.

## Automating the data pulls

Both stubs document their real constraints before you build on them:

- `ingest/dataforseo.py` — the endpoint, India location code, and how to avoid
  paying per keyword per call.
- `ingest/amazon_paapi.py` — worth reading before planning around it: PA-API needs
  an Associates account with qualifying sales, returns 100 SKUs per query, and
  **does not return review text** at all.

## Roadmap

Phase 1 is deliberately the two platforms with clean access. The rest, ordered so
the hardest-to-source data comes last:

- **Phase 2** — Amazon review text and Meta Ad Library. Unlocks the promise–delivery
  gap: brands advertising a benefit that their own 1–2★ reviews contradict. Both
  need a data vendor or a human capture step; this is the largest cost line.
- **Phase 3** — Blinkit (occasion and pack-size gaps, pincode-level by nature) and
  Reddit (how consumers phrase the problem vs how brands advertise it).

## Tests

```bash
python3 -m pytest tests/ -q
```

# deck-llm

deck-llm turns a plain-English request into a PowerPoint deck built from your data warehouse. The LLM runs either on the local Omen PC or on a rented GPU server that starts only when needed.

This is **Phase 1**: the pipeline with a base model and prompts, and no fine-tuning yet. Every run is logged in a form that becomes training data for Phase 2.

```
request ──► semantic layer (RAG) ──► LLM writes SQL ──► read-only warehouse
                                         ▲  fix on error        │
                                         └──────────────────────┤
                                                                ▼
.pptx ◄── python-pptx renderer ◄── validate ◄── LLM writes deck JSON ◄── Python computes facts
                                     │  numbers must trace to data; repair loop
                                     ▼
                              runs/run-*.json  (review → Phase 2 training data)
```

## Design rules (keep these when extending)

- **Facts come from the warehouse at run time, never from model weights.** Fine-tuning will teach format and tone, not numbers.
- **Python does the arithmetic** (`analysis.py`). The model gets pre-computed, pre-formatted facts and may only quote them.
- **Every number on a slide is traced** back to a query result or fact (`validate.py`). Anything untraced goes back to the model to fix. If it is still wrong after the repair rounds, the run is flagged `NEEDS REVIEW`.
- **The model outputs JSON, never slides.** Charts and tables reference a query by `query_id`, so the plotted data is exactly what the warehouse returned. Your template controls the look.
- **The warehouse is read-only three times over:** a read-only DB user, a parser that allows a single `SELECT` only (`warehouse.py`), and a row cap. SQLite files are also opened read-only.

## Quick start (no GPU needed)

On Windows PowerShell (on Linux/macOS, use `source .venv/bin/activate` instead of the second line):

```bash
cd deck-llm
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

python -m deckllm sample-db
python -m deckllm generate "Revenue review: monthly trend, regions, margin by category" --backend mock
python -m pytest
```

- `sample-db` builds a small **invented** retail warehouse.
- The `mock` backend uses rule-based planning and writing in place of a model. Use it to test the pipeline and your template. It is also the baseline a model has to beat.

## Run with a model on the Omen PC

1. Install [Ollama](https://ollama.com).
2. Pull an instruct model sized to the GPU:

   | VRAM | Model size (4-bit) |
   |---|---|
   | 8 GB | about 7–8B |
   | 12–16 GB | about 14B |
   | 24 GB or more | up to about 32B |

   ```bash
   ollama pull qwen2.5:14b-instruct
   ```

   Models that are strong at SQL and JSON work best. Use the newest generation available.
3. Set `backends.local.model` in `config.yaml` to that tag.
4. Check and run:

   ```bash
   python -m deckllm check
   python -m deckllm generate "Q2 regional performance vs target" --audience exec
   ```

`check` confirms the semantic layer matches the warehouse and that each backend responds.

## Run on the rented server, on demand

1. On the GPU server, run vLLM:

   ```bash
   vllm serve Qwen/Qwen2.5-14B-Instruct-AWQ --api-key <key>
   ```

2. In `config.yaml`, set `backends.remote.base_url` and `model`.
3. Put the key in the environment variable `DECKLLM_REMOTE_API_KEY`. Never put it in the file.
4. For on-demand use, set `start_cmd` and `stop_cmd`, for example `runpodctl start pod <id>` and `runpodctl stop pod <id>`, or a `curl` call to your provider's API.

   `generate --backend remote` then starts the server, waits until it is ready, runs, and stops the server again. It only stops a server it started itself.

Both backends use the OpenAI-compatible API, so switching between them is only a config change.

## Connect your warehouse

1. Create a **read-only** DB user. Set a statement timeout on that user, for example Postgres `ALTER ROLE ... SET statement_timeout='30s'`.
2. Put the SQLAlchemy URL in the environment variable `DECKLLM_WAREHOUSE_URL`. URLs usually contain a password, so keep it out of `config.yaml`.
3. Set `warehouse.dialect`, which is the sqlglot dialect (`postgres`, `snowflake`, `bigquery`, `tsql`…).
4. Install the matching driver (see `requirements.txt`).
5. Copy `semantic/sample_retail.yaml` and describe your own data in it:

   | Section | What goes in it |
   |---|---|
   | `tables` | What each table and column means: grain, units, allowed values |
   | `metrics` | The exact formula for each KPI and its `format` (`currency`, `percent` stored as a fraction, or `number`), plus synonyms people use for it |
   | `glossary` | Business terms and abbreviations |
   | `tone` | House style, with one block per audience (`exec`, `analyst`, …) |
   | `example_queries` | 10–30 known-good queries. They give the model the most help, and the `mock` backend uses them directly. |

6. Run `python -m deckllm check` to find mismatches.

**Data privacy:** queries always run from the machine running deck-llm. With `--backend remote`, query results and facts are sent to the rented server. Keep sensitive data on `local`.

## Company template

1. Set `template: path/to/brand.pptx` in the config.
2. Map `layouts` to the template's layout names. Open the template in PowerPoint and check View → Slide Master for the names.

Fonts, colours and logos then come from the template.

## Review loop (this builds Phase 2)

Each run writes `runs/run-<time>.json`. It holds the request, the retrieved context, the SQL, the results, the facts, the deck JSON and any issues. To review a run:

1. Fix the `deck` section by hand: titles, wording, slide order.
2. Re-render it with `python -m deckllm render runs/run-<time>.json`. This does not use the warehouse or the model. It warns if an edit added a number that isn't in the data.
3. Set `"review": {"approved": true}`.

About 500–2,000 approved runs make the fine-tuning set for Phase 2.

`runs/` and `out/` are git-ignored because they contain warehouse data.

## Layout

| Path | Contents |
|---|---|
| `deckllm/pipeline.py` | Orchestration, SQL and deck repair loops, run logging |
| `deckllm/semantic.py` | Semantic layer and keyword retrieval (switch to embeddings once it is large) |
| `deckllm/warehouse.py` | SQL guard and read-only execution |
| `deckllm/analysis.py` | Facts (totals, changes, rankings, shares) and number formatting |
| `deckllm/validate.py` | Reference checks and number tracing |
| `deckllm/llm.py` | OpenAI-compatible client with schema-validated JSON and retries |
| `deckllm/server.py` | On-demand start and stop of the remote server |
| `deckllm/render.py` | python-pptx renderer: title, section, bullets, kpi, chart (bar, line, pie), table |
| `deckllm/heuristic.py` | Mock backend |
| `deckllm/prompts.py` | Prompts. Their tone and structure rules move into fine-tuning in Phase 2. |

## Known limits (Phase 1)

- Retrieval is keyword overlap. That is fine for a few hundred semantic-layer entries.
- Number tracing allows rounding to the precision the number is written with. It skips years, `Q3`/`FY24`-style labels, and whole numbers up to 12 ("top 5").
- The mock writer's titles are descriptive, not insight-led. Writing insight-led titles is the model's job.

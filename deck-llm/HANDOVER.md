# deck-llm handover

This is for a Claude Code session running on the user's Omen PC (Windows). Read this file and README.md before changing anything.

## Goal

The user wants an LLM that makes presentations from their data warehouse. It should explain:
- formats and tables
- what the data means
- key facts and concepts
- business understanding
- the right tone

It runs either locally on the Omen PC or on a rented GPU server that starts on demand.

The plan has four phases:

1. **Phase 1:** pipeline, base model and prompts. This is done.
2. **Phase 2:** collect reviewed runs as training data.
3. **Phase 3:** QLoRA fine-tune with Unsloth, then export GGUF for the Omen and AWQ for vLLM.
4. **Phase 4:** on-demand server automation and a feedback loop.

## State, as of 2026-12-17

The code is on branch `claude/eloquent-hamilton-waxssm` of `saiharsh99/Metrics-Made-Easy`, in `deck-llm/`. It was built in a cloud session.

**Verified there (Linux):**
- All 18 tests pass (`python -m pytest`).
- `--backend mock` runs end to end on the sample warehouse.
- The OpenAI-compatible client works against a stand-in HTTP server.
- Decks were rendered and checked visually through LibreOffice.

**Not yet verified:**
- Anything on Windows.
- Any real model (Ollama or vLLM).
- Any real warehouse.
- `start_cmd`/`stop_cmd` with a real provider.

## Load-bearing decisions (they look simplifiable but aren't)

1. **No facts in model weights.** Numbers come from the warehouse at run time. Fine-tuning, later, teaches format, tone and structure only.
2. **Python does all arithmetic** (`analysis.py`). The model only quotes pre-formatted facts. Don't let prompts ask it to compute.
3. **Number tracing** (`validate.py`) checks every number on a slide against the results and facts, then runs a repair loop with the model. Removing it brings back hallucinated figures.
4. **Charts and tables reference `query_id` plus column names.** The model never re-types data series.
5. **The model outputs deck JSON** (`schema.py`). Only `render.py` touches python-pptx.
6. **The warehouse is read-only three times over:**
   - a read-only DB user
   - `guard_sql`, which allows a single SELECT only
   - SQLite opened with `mode=ro`

   Keep all three.
7. **Rates are stored as fractions** (0.125), and `format: percent` displays them ×100. The semantic layer, the prompts and the tracing all assume this.
8. **`OnDemandServer` only stops a server it started itself**, so it never kills a server someone else is using.
9. **`runs/` and `out/` hold warehouse data** and are git-ignored. Don't commit them.
10. **`sample/warehouse.db` and `semantic/sample_retail.yaml` describe INVENTED data.** They are not the user's business.

## Next steps on the Omen

1. **Set up:**

   ```bash
   cd deck-llm
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   python -m pytest
   python -m deckllm sample-db
   ```

   Fix any Windows-specific failures, such as paths or the SQLite `as_uri` handling in `warehouse.py`.
2. **Find the GPU and VRAM:**

   ```bash
   nvidia-smi
   ```

   Then pick the model size from the README table and run `ollama pull <model>`. Set `backends.local.model` in `config.yaml`.
3. **Test with the real model:** run `python -m deckllm check`, then `python -m deckllm generate "..." --backend local`. Inspect the run log in `runs/`. Expect to tune `prompts.py`. Repairs on SQL and decks are logged as `[sql] ... failed` and `[deck] repairing`.
4. **Connect the warehouse:**
   - Ask the user for the warehouse type.
   - Create a read-only user.
   - Set `DECKLLM_WAREHOUSE_URL` as an environment variable, never in the file.
   - Set `warehouse.dialect` in `config.yaml`.
   - Install the driver.
5. **Write the user's semantic layer** (copy `sample_retail.yaml`). Example queries matter most. Validate with `check`.
6. **Company template:** set `template` and `layouts` in `config.yaml` (layout names come from the template's slide master).

## Open questions for the user

- The Omen's GPU, VRAM and system RAM.
- The warehouse type and how to access it.
- Whether they have a company .pptx template and past decks. Past decks are Phase 2 training material.
- Which rented GPU provider they use. That determines `start_cmd`/`stop_cmd`.

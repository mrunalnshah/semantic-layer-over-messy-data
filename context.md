# Context: Trusted Answers from Messy Data

CS 5130 · Mark Wagh, Mrunal Shah · last updated 2026-12-02

Goal: build a semantic layer over messy CFPB complaint data and test whether it makes LLM-written SQL more accurate than the raw schema. Every run uses the same model, prompt and questions; only the context changes, across three setups: raw schema · clean tables · clean tables + semantic layer.

Status: the data pipeline and semantic layer are built (download, sampling, dbt star schema with 55 tests, semantic layer with 15 metrics), and the query path has an LLM router, the three-setup switch and SQL table/column checks. Next: the evaluation (benchmark, per-setup gold SQL, error labels, experiment runner).

This file tracks where the project stands: tick Progress, add Decisions, close Open questions.

| Looking for | Go to |
|---|---|
| how it's built (diagrams, module contracts) | [docs/architecture.md](docs/architecture.md) |
| how it's measured (setups, scoring, CI) | [docs/evaluation.md](docs/evaluation.md) |
| how to run it | [README.md](README.md) |
| how to build it, file by file | [steps.md](steps.md) |

## Data

CFPB Consumer Complaint Database: one CSV, one row per complaint, 18 columns (date, product, issue, company, state, company response, optional narrative, …). It's messy: one wide table, dates and yes/no fields stored as text, many blanks, categories renamed in 2017 and 2023.

- Source: https://files.consumerfinance.gov/ccdb/complaints.csv.zip (refreshed daily)
- Our snapshot: CFPB export of 2026-12-01 (recorded in `data/snapshot.json` and in the `raw_load_info` table; don't `--refresh` mid-experiment)
- Rows: 19,556,230 in the file, 15 columns (this export has no narrative column), 2011-12-01 to 2026-11-30
- Experiments use a deterministic random sample of 1,000,000 rows (seed 42); see [docs/data.md](docs/data.md)

## Decisions

- Raw stays raw: `load.py` copies the CSV untouched, all as text. Every cleaning rule lives in dbt, so there's one place to look.
- One entry point: the UI and evals call only `ask()`.
- Only the context changes between setups, so accuracy differences come from the context, not the model or prompt.
- The LLM writes plain SQL; the SQL compiler only pulls it out of the reply (decided 2026-11-09). The compiler owns that reply format: the prompt asks for exactly what it parses, so changing the format is a one-file change.
- DuckDB gets a fresh read-only connection per query: generated SQL can't change the data, and dbt can rebuild the database while the app is open.
- Unusable SQL is an answer, not an exception: `ask()` returns an `Answer` with `error` set, so callers handle one type and evals can label errors. Infrastructure failures (Ollama down, no database) still raise, so they can't hide behind a low score.
- The benchmark and the scoring rule exist once, shared by pytest and promptfoo, so the two can't disagree.
- promptfoo always starts through `eval/run_promptfoo.py`: it hands promptfoo the project's Python and finds npx on every OS (`uv run npx` fails on Windows), so there is one command for everyone, CI included.
- Files are named for their job, not their tool (`sql_checker.py`, not `sqlglot.py`), so swapping a tool doesn't rename a module.
- The download is snapshot-pinned: `pipeline.download` skips if `data/complaints.csv` exists; a new snapshot needs `--refresh`. It resumes interrupted downloads (HTTP Range) and retries with growing waits (decided 2026-12-02).
- Load a random sample, not the first rows: the CSV is newest-first, so its head hides the 2017/2023 renames. The sample is `ORDER BY hash(Complaint ID, seed) LIMIT n`: exact and repeatable on any machine (2026-12-02).
- Renames are data, not code: three seeds (`product_map`, `sub_product_map`, `issue_map`) map old names to CFPB's current ones; the most specific rule wins. Raw names stay in `int_complaints_mapped` for audit (2026-12-02).
- Semantic layer format (closes open question 4): our own YAML inside dbt's `semantic_layer.yml`, not MetricFlow. Descriptions and tests are standard dbt; metrics and glossary sit in `fct_complaints`' `config.meta`. Allowed values come from `allowed_values` tests, so what the LLM is told is what the data is tested to hold. `pipeline/semantic_layer.py` is the only code that reads the file (2026-12-02).
- Setups are chosen by the `SETUP` env var (`raw` / `clean` / `semantic`, default `semantic`), handled only in `context_builder.py`. `clean` shows table and column names with primary and foreign keys; `semantic` adds descriptions, values, metrics and glossary (2026-12-02).
- Router (closes open question 1): the LLM decides "about the data or not" (`llm.classify`, structured JSON output, few-shot as chat turns). Out-of-scope messages get a short LLM reply and no SQL. Anything but a clear OTHER goes down the SQL path, so data questions are never lost (2026-12-02).
- The SQL checker also rejects unknown tables, table functions (`read_csv(...)`: file access) and unknown columns. Only SQLGlot's "could not be resolved" verdict rejects; other qualifier errors defer to DuckDB, so valid SQL is never blocked by a SQLGlot gap (2026-12-02).
- Ollama's context window is set to 8,192 tokens: the semantic context is ~3k tokens, and Ollama silently cuts prompts that overflow its smaller default (2026-12-02).

## How we design and write

From *A Philosophy of Software Design* (John Ousterhout):

- Deep modules: one small function in front, the real work hidden behind it. If callers need to know how it works, fix the interface.
- Information hiding: each design decision lives in one module. Two files that always change together mean the knowledge is in the wrong place.
- Pull complexity down: a module handles its own hard cases instead of pushing them onto callers.
- Comment first: write what a function promises before writing its code. Comments say what code can't (why, contracts, edge cases), not what the next line does.
- One name per idea, used everywhere: always "setup", never "mode" or "variant".

## Open questions

1. ~~Router: what does it decide?~~ Decided: data question vs. out of scope (see Decisions). Still open: should it also pick the relevant tables/metrics (experiment M1)?
2. pytest vs. promptfoo: both run the same benchmark for now. Later, pytest as the accuracy gate and promptfoo for comparing setups side by side?
3. Experiment model: Llama 3.2 (3B) is the setup default. Which Llama for the real runs?
4. ~~Semantic layer format~~ Decided: our own YAML in dbt (see Decisions).
5. Gold SQL for the raw setup: raw names differ from clean ones (e.g. 'Credit reporting, credit repair services, ...' vs. the current name). Per-question raw gold SQL, or score on result values only?

## After setup (research backlog)

- [x] dbt: profile the raw table, one model per cleaning rule, split into complaints / company / product / issue / location, map old category names to current ones.
- [x] Semantic layer: describe every table and column; 15 metrics as fixed SQL (e.g. timely response rate).
- [x] Context builder: read the semantic layer; add the setup switch (raw / clean / semantic).
- [x] Router: out-of-scope messages get a reply, not SQL.
- Benchmark: 50–80 questions with gold SQL, written before the semantic layer so they're fair.
- Eval: label every error (bad SQL, wrong table, wrong filter, …).

## Progress

Each step's files, commands and check are in steps.md.

- [x] 0 Tools + data: `uv`, `ollama`, `node` print versions; `data/complaints.csv` exists
- [x] 1 Data → DuckDB: `raw_complaints` has 10,000 rows
- [x] 2 dbt: `dbt run` passes; `complaints` has 10,000 rows
- [x] 3 Query time: `python -m query.ask` prints SQL + answer; the chat UI answers in the browser
- [x] 4 Evals: pytest prints an accuracy; `promptfoo view` shows each question
- [ ] 5 CI: a push turns the GitHub Actions check green
- [x] 6 Data pipeline: `python -m pipeline` downloads, samples 1M rows, `dbt build` passes 66/66, semantic layer check OK
- [x] 7 Query path: router, three setups, SQL table/column checks, assumptions in every answer

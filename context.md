# Context: Trusted Answers from Messy Data

CS 5130 · Mark Wagh, Mrunal Shah · last updated 2026-11-09

Goal: build a semantic layer over messy CFPB complaint data and test whether it makes LLM-written SQL more accurate than the raw schema. Every run uses the same model, prompt and questions; only the context changes, across three setups: raw schema · clean tables · clean tables + semantic layer.

Status: the end-to-end skeleton runs (Steps 0–4). Every module is a placeholder. Next: push and turn CI green (Step 5), then the research backlog.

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
- Our snapshot: downloaded on ____ (fill in; don't re-download mid-experiment)
- Rows: first 10,000 during setup, ~1M for experiments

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

## How we design and write

From *A Philosophy of Software Design* (John Ousterhout):

- Deep modules: one small function in front, the real work hidden behind it. If callers need to know how it works, fix the interface.
- Information hiding: each design decision lives in one module. Two files that always change together mean the knowledge is in the wrong place.
- Pull complexity down: a module handles its own hard cases instead of pushing them onto callers.
- Comment first: write what a function promises before writing its code. Comments say what code can't (why, contracts, edge cases), not what the next line does.
- One name per idea, used everywhere: always "setup", never "mode" or "variant".

## Open questions

1. Router: what does it decide? (data question or not? which part of the semantic layer?) Not decided; until then its placeholder sends every question down the one path we have.
2. pytest vs. promptfoo: both run the same benchmark for now. Later, pytest as the accuracy gate and promptfoo for comparing setups side by side?
3. Experiment model: Llama 3.2 (3B) is the setup default. Which Llama for the real runs?
4. Semantic layer format: dbt's built-in metrics (MetricFlow), or our own YAML that the context builder reads?

## After setup (research backlog)

- dbt: profile the raw table, one model per cleaning rule, split into complaints / company / product / issue / location, map old category names to current ones.
- Semantic layer: describe every table and column; ~12 metrics as fixed SQL (e.g. on-time response rate).
- Context builder: read the semantic layer; add the setup switch (raw / clean / semantic).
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

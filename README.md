# Trusted Answers from Messy Data

A semantic layer over the messy [CFPB Consumer Complaint Database](https://www.consumerfinance.gov/data-research/consumer-complaints/), queried in plain English by a local Llama model.

> **Research question:** does a semantic layer make LLM-written SQL more accurate than the raw schema?

```mermaid
flowchart LR
    CSV[("CFPB CSV")] --> P["1 · Pipeline<br/>Python → DuckDB → dbt"]
    P --> DB[("DuckDB<br/>+ semantic layer")]
    DB --> Q["2 · Query time<br/>question → SQL → answer"]
    Q --> E["3 · Evaluation<br/>pytest + promptfoo"]
    E --> ACC(["accuracy"])
```

**Status:** the data pipeline (download → load → dbt star schema → semantic layer) and the query path (LLM router, three context setups, SQL checks, assumptions) are built. Next: the evaluation benchmark. Progress: [context.md](context.md#progress).

## Run

Needs [uv](https://docs.astral.sh/uv/), [Ollama](https://ollama.com) running with `llama3.2`, and [Node.js](https://nodejs.org) 20+ (for promptfoo only). The pipeline downloads the CFPB data itself. First-time setup: [steps.md](steps.md).

```bash
uv sync                                    # install
uv run python -m pipeline                  # download (once) → 1M-row sample → dbt build → check
uv run chainlit run query/chat.py          # chat UI at localhost:8000
uv run pytest eval -s                      # benchmark accuracy
uv run python eval/run_promptfoo.py eval   # score each question
uv run python eval/run_promptfoo.py view   # browse the scores
```

Pipeline options and single steps:

```bash
uv run python -m pipeline --refresh        # download today's CFPB file (replaces the snapshot)
uv run python -m pipeline --rows 10000     # small, fast database
uv run python -m pipeline.download         # just the download (resumes if interrupted)
uv run python -m pipeline.load --rows N    # just the load
uv run --directory pipeline/dbt dbt build  # just dbt: seeds, models, tests
uv run python -m pipeline.semantic_layer   # just the semantic layer check
```

Choose what the LLM is told about the data with `SETUP` (default `semantic`):

```bash
SETUP=raw      uv run chainlit run query/chat.py   # C1: the raw wide table only
SETUP=clean    uv run chainlit run query/chat.py   # C2: clean star schema, names and keys only
SETUP=semantic uv run chainlit run query/chat.py   # C3: clean schema + semantic layer
uv run python -m query.context_builder             # print the context the LLM gets
```

## Docs

| Doc | Answers |
|---|---|
| [Architecture](docs/architecture.md) | How is it built? Diagrams and module contracts |
| [Evaluation](docs/evaluation.md) | How is it measured? Setups, scoring, CI |
| [Context](context.md) | Where does it stand? Decisions, open questions, progress |
| [Data](docs/data.md) | What was messy, and how was each problem cleaned? |
| [Steps](steps.md) | How was the skeleton built? Every file and command |

## Repo map

```
pipeline/                 1 · data pipeline (`python -m pipeline` runs it all)
├── download.py           CFPB zip → data/complaints.csv, resumable, snapshot-pinned
├── load.py               random sample → raw_complaints, every column as text
├── semantic_layer.py     reads + validates semantic_layer.yml
└── dbt/
    ├── seeds/            category renames (product, sub-product, issue), US states
    └── models/           staging → intermediate → fct_complaints + 4 dims; semantic_layer.yml
query/                    2 · query time
├── ask.py                ask(question) → Answer: the one entry point
├── router.py … answer_composer.py    one file per box in the diagram
└── chat.py               Chainlit UI
eval/                     3 · evaluation
├── questions.yaml        the benchmark: question + gold SQL
├── score.py              what "correct" means
├── test_benchmark.py     pytest runner
└── run_promptfoo.py      promptfoo runner, any OS
data/                     CSV + DuckDB (gitignored, except sample.csv for CI)
.github/workflows/        CI: rebuild + both evals on every push
```

CS 5130, Fall 2026 · Mark Wagh, Mrunal Shah

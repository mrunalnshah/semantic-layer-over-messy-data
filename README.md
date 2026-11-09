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

**Status:** the end-to-end skeleton runs; every module is a placeholder. Progress: [context.md](context.md#progress).

## Run

Needs [uv](https://docs.astral.sh/uv/), [Ollama](https://ollama.com) running with `llama3.2`, [Node.js](https://nodejs.org) 20+, and the CFPB CSV at `data/complaints.csv`. First-time setup: [steps.md](steps.md).

```bash
uv sync                                    # install
uv run python -m pipeline.load             # CSV → DuckDB (first 10,000 rows)
uv run --directory pipeline/dbt dbt run    # build the dbt models
uv run chainlit run query/chat.py          # chat UI at localhost:8000
uv run pytest eval -s                      # benchmark accuracy
uv run python eval/run_promptfoo.py eval   # score each question
uv run python eval/run_promptfoo.py view   # browse the scores
```

## Docs

| Doc | Answers |
|---|---|
| [Architecture](docs/architecture.md) | How is it built? Diagrams and module contracts |
| [Evaluation](docs/evaluation.md) | How is it measured? Setups, scoring, CI |
| [Context](context.md) | Where does it stand? Decisions, open questions, progress |
| [Steps](steps.md) | How do I build it? Every file and command |

## Repo map

```
pipeline/                 1 · data pipeline
├── load.py               CSV → raw_complaints, every column as text
└── dbt/models/           complaints.sql, semantic_layer.yml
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

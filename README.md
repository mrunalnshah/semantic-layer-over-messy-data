# Trusted Answers from Messy Data

A semantic layer over the messy [CFPB Consumer Complaint Database](https://www.consumerfinance.gov/data-research/consumer-complaints/), queried in plain English by a local Llama model, with a benchmark that measures how much each component helps.

> **Research question:** which components make a small local LLM answer questions about messy data correctly, from simple counts to vague multi-part questions such as "What are the most serious complaints, which companies have them, and which are safe?"

## The architecture

One architecture, built up one component at a time. Each **step** is a folder in [architecture/](architecture/README.md) that adds one component to the step before it, and the benchmark measures what that component gained or lost. This is the finished design:

```mermaid
flowchart TB
    Q(["question"]) --> PLAN["plan the parts (LLM)<br/>complete questions, in order, each in or out of scope"]
    PLAN -->|"part out of scope"| WHY["say why"]
    PLAN --> LOOK
    subgraph PART ["for each part, in order"]
        LOOK["look up words and names<br/>approved definitions; names matched by RAG"] --> SQL["write SQL (LLM)<br/>semantic layer, ready tables, examples"]
        SQL --> FIX["check and run it<br/>fix once if it can't run"] --> CHECK["check the result<br/>no rows, ties, odd sizes"]
    end
    DEF[("definitions/<br/>approved by people")] --> LOOK
    READY[("ready tables<br/>built by dbt")] --> SQL
    CHECK --> ANS["build the answer (code)<br/>tables, meanings, caveats"]
    WHY --> ANS
    ANS --> A(["answer"])
```

| Step | Adds | Author | Status |
|---|---|---|---|
| [s0_raw_schema](architecture/s0_raw_schema/) | The baseline: the LLM sees only the raw table's schema | Mrunal Shah | built |
| [s1_clean_tables](architecture/s1_clean_tables/) | A clean star schema, built by dbt: names, types, keys | Mark Wagh | built |
| [s2_semantic_layer](architecture/s2_semantic_layer/) | The semantic layer: descriptions, allowed values, 15 metrics, a glossary | Mark Wagh | built |
| [s3_sql_repair](architecture/s3_sql_repair/) | SQL that can't run goes back to the LLM once, with the error | Mrunal Shah | built |
| [s4_definitions](architecture/s4_definitions/) | Approved meanings and defaults ("serious", "safe", "last 3 years"), looked up by code | Mrunal Shah | built |
| [s5_ready_tables](architecture/s5_ready_tables/) | Ready-made tables for the hard words, so the LLM writes short SQL | Mrunal Shah | built |
| [s6_question_plan](architecture/s6_question_plan/) | The LLM plans the parts; code writes each part's SQL on s5's tables and builds the answer | Mrunal Shah | built |
| [s7_name_matching](architecture/s7_name_matching/) | Company and issue names matched to the data's names: short names, typos, shared words (the RAG step) | Mrunal Shah | built |
| [s8_result_checks](architecture/s8_result_checks/) | Code checks each result: no rows, the wrong size, ties, a condition left out; the model retries once | Mrunal Shah | built |
| [s9_worked_examples](architecture/s9_worked_examples/) | 8 worked examples in the plan prompt: made-up questions with their plans | Mrunal Shah | built |

A diagram of every step with what it adds, how multi-part questions work, where RAG is used, the tools and the metrics: [docs/design.md](docs/design.md).

## How it's measured

```mermaid
flowchart LR
    CSV[("CFPB CSV")] --> P["1 · Pipeline<br/>load → build each step's tables"]
    P --> DB[("DuckDB<br/>raw table + one schema<br/>per step with tables")]
    DB --> Q["2 · Query time<br/>question → context → SQL → answer"]
    Q --> E["3 · Benchmark<br/>same questions, frozen answers"]
    E --> R(["results/REPORT.md<br/>accuracy per step"])
```

The **benchmark** ([eval/](eval/README.md)) asks every step the same questions, on the same frozen data, with the same model. It saves every run to [results/](results/REPORT.md), so each component's effect stays on record. It has 150 questions in two sets:
- 100 about the messes in the data;
- 50 worded the way real users ask, with nicknames, "last year", judgment words like "serious" and several questions in one, with a correct answer for every part.

The vague words have one written-down meaning each, in [definitions/](definitions/README.md).

**Status:** all ten steps, s0 to s9, are built, and so are the pipeline, the query path and the benchmark. On the 150 questions of benchmark v2 they score 16%, 23%, 34%, 40%, 40%, 39%, 37%, 39%, 49% and 55% ([results/REPORT.md](results/REPORT.md)).
- The 50 real-user questions and their definitions are drafts, awaiting review ([eval/REVIEW.md](eval/REVIEW.md)).
- Next: re-test s0 to s3 on all 150, then build s4 (definitions).

Progress: [context.md](context.md#progress).

## Run

Needs [uv](https://docs.astral.sh/uv/) and [Ollama](https://ollama.com) running with `llama3.2`. [Node.js](https://nodejs.org) 20+ is needed only for the optional promptfoo viewer. First-time setup: [steps.md](steps.md).

```bash
uv sync                                            # install
uv run python -m pipeline                          # load the full data, build every architecture, check
uv run python eval/run.py --note "what changed"    # benchmark every architecture → results/REPORT.md
uv run chainlit run query/chat.py                  # chat UI at localhost:8000 (architecture s2)
```

There are two datasets. `full` (the default) is every complaint in `data/complaints.csv`, which the pipeline downloads if it is missing. Its frozen answers need the team's snapshot of that file: see [eval/README.md](eval/README.md#datasets-and-fingerprints). `sample` is the committed 500-row `data/sample.csv`, used by CI and for quick checks:

```bash
uv run python -m pipeline --dataset sample
uv run python eval/run.py --dataset sample --limit 10
CFPB_DATASET=sample uv run pytest eval -s          # smoke checks, as CI runs them
```

**Try the final architecture, s9, from a fresh clone** (needs uv and Ollama with `llama3.2`; the sample takes a few minutes, the full data downloads about 5.8 GB):

```bash
git clone -b feature/insight-architecture https://github.com/mrunalnshah/semantic-layer-over-messy-data.git
cd semantic-layer-over-messy-data
uv sync
ollama pull llama3.2
uv run python -m pipeline --dataset sample -a s9_worked_examples       # or leave out --dataset for the full data
uv run python -m query.ask --dataset sample -a s9_worked_examples "How many complaints came from Texas?"
uv run python eval/run.py --dataset sample -a s9_worked_examples --limit 10
```

On the full data, asking works on any download, but the benchmark scores only the team's snapshot of `data/complaints.csv` (see [Datasets and fingerprints](eval/README.md#datasets-and-fingerprints)).

Pick an architecture with `-a` (or `ARCHITECTURE` for the chat UI; the default is `s2_semantic_layer`). Building one also builds the dbt projects it reads, in order: s9 uses s5's tables, and s5's are built from s1's.

```bash
uv run python -m pipeline -a s1_clean_tables                 # build just one
uv run python eval/run.py -a s0_raw_schema                    # benchmark just one
uv run python -m query.ask -a s1_clean_tables "How many complaints came from Texas?"
uv run python -m architecture.s2_semantic_layer.context       # print what the LLM is told
ARCHITECTURE=s0_raw_schema uv run chainlit run query/chat.py
```

Pipeline options and single steps:

```bash
uv run python -m pipeline --refresh               # download today's CFPB file: a new snapshot, so re-freeze the answers
uv run python -m pipeline --reload                # reload raw_complaints even if the CSV is unchanged
uv run python -m pipeline --rebuild               # rebuild every architecture even if current
uv run python -m pipeline.download                # just the download (resumes if interrupted)
uv run python -m pipeline.load --dataset sample   # just the load
uv run python -m architecture.s1_clean_tables.semantic_layer   # just s1's semantic layer check
```

To add your own architecture, copy [architecture/_template/](architecture/_template/) and follow [architecture/README.md](architecture/README.md).

## Docs

| Doc | Answers |
|---|---|
| [Architectures](architecture/README.md) | What is an architecture, and how do I add one? The contract and the fairness rules |
| [Benchmark](eval/README.md) | How is it measured? Cases, datasets, scoring, failure types, running, the report |
| [Results](results/REPORT.md) | Which architecture wins, by category, with every run's history |
| [Design](docs/design.md) | What are we building? The finished design, a diagram of every step, where RAG is used, the tools, the metrics |
| [Plan](docs/plan.md) | What's left, and in what order? The iterations to December 8, the rules, the schedule, the deck and the report |
| [System](docs/architecture.md) | How is the code built? Diagrams and module contracts |
| [Evaluation design](docs/evaluation.md) | The experiment in one page |
| [Data](docs/data.md) | What was messy, and how did s1 clean it? |
| [Context](context.md) | Where does it stand? Decisions, open questions, progress |
| [Steps](steps.md) | How was the skeleton built? Every file and command |

## Repo map

```
pipeline/                    1 · data pipeline (`python -m pipeline` runs it all)
├── download.py              CFPB zip → data/complaints.csv, resumable, snapshot-pinned
├── datasets.py              the datasets: full (every row) and sample (data/sample.csv)
├── load.py                  CSV → raw_complaints (every column as text) + its fingerprint
├── definitions.py           definitions/*.csv → schema definitions + its fingerprint
└── build.py                 dbt build of each architecture into its own schema, when it changed
architecture/                one folder per step of the architecture (README: how to add one)
├── __init__.py              loads and checks a step: architecture.yaml (incl. pipeline switches) + context.py
├── profiles.yml             the one dbt profile every step builds with
├── _template/               copy this to start a new step
├── s0_raw_schema/           the baseline: the raw table's schema only
├── s1_clean_tables/         dbt star schema (dbt/), semantic_layer.yml; names and keys only
├── s2_semantic_layer/       s1's tables + the whole semantic layer
└── s3_sql_repair/           s2 + the repair step (pipeline: repair: 1)
query/                       2 · query time
├── ask.py                   ask(question, architecture) → Answer: the one entry point; runs the pipeline steps
├── router.py … answer_composer.py    one file per box in the diagram
└── chat.py                  Chainlit UI
eval/                        3 · benchmark (README: cases, scoring, running)
├── cases.yaml               150 questions + gold SQL (per part) against the raw table and the definitions
├── answers/                 gold results, frozen per dataset
├── REVIEW.md                what to review in benchmark v2 before the numbers are final
├── run.py                   runs it → results/runs/*.json + results/REPORT.md
├── score.py                 what "correct" means
├── report.py                builds REPORT.md; --show prints one answer in full
├── test_score.py            the scoring rule's worked examples
├── test_report.py           the report's noise check (won, lost, McNemar)
├── test_cases_file.py       how cases.yaml is read: parts, question sets, definitions
├── test_benchmark.py        pytest smoke checks (CI)
├── test_pipeline_steps.py   the pipeline switches and the repair step, with a fake LLM
└── test_fresh_start.py      the model reload before each architecture, with a fake Ollama
definitions/                 business definitions people approve (draft): vague words (terms.yaml), severity of each issue
docs/                        design (every step, RAG, tools, metrics), system, evaluation and data pages
results/                     committed run files and REPORT.md
data/                        CSV + DuckDB files (gitignored, except sample.csv for CI)
.gitattributes               keeps git from changing sample.csv's bytes (they are fingerprinted)
.github/workflows/           CI: sample data, every architecture, smoke checks, a short run
```

CS 5130, Fall 2026 · Mark Wagh, Mrunal Shah

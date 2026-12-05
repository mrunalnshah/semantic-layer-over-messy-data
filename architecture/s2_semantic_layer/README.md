# s2: Clean star schema + semantic layer

*Author: Mark Wagh · Builds on: s1 · Tables: `s1_clean_tables` (it builds none of its own) · Shared prompt*

## Idea

Mark's full design: s1's clean tables, plus a **semantic layer** in the prompt that says what every table and column means, which values a category column can take, how each business metric is computed, and what business terms mean. The tables and the SQL path are the same as s1's, so s2 minus s1 is the value of the semantic layer alone.

## How it answers

What s2 adds to [s1](../s1_clean_tables/) is in yellow. Every step's diagram, and the finished design: [docs/design.md](../../docs/design.md#step-by-step).

```mermaid
flowchart LR
    SL["semantic layer<br/>descriptions, allowed values,<br/>15 metrics, glossary"]:::added --> CTX
    STAR[("clean star schema · s1")]:::store -.-> CTX
    Q(["question"]) --> CTX["context<br/>s1's CREATE TABLEs + their meaning"]
    CTX --> LLM["LLM writes SQL"] --> CHK["check SQL"] --> RUN["run SQL"] --> A(["answer"])
    STAR -.-> RUN
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
    classDef store fill:#dbeafe,stroke:#1d4ed8,color:#111
```

## Results

On the first 100 questions (full data, llama3.2, 2026-12-05): **55%**, +21 points over s1, with 80% of its SQL running. Question by question it won 26 and lost 5 against s1, well beyond noise. 20 of its 45 failures were SQL that never ran (11 unknown columns, 8 DuckDB errors, 1 parse error), which is what [s3](../s3_sql_repair/) repairs. The re-test on all 150 questions replaces these numbers: [results/REPORT.md](../../results/REPORT.md).

## What the LLM sees

The same five `CREATE TABLE` statements as s1, with everything in s1's [semantic_layer.yml](../s1_clean_tables/dbt/models/semantic_layer.yml) added:

| Part | From the file | Example |
|---|---|---|
| About | `fct_complaints` `config.meta.about` | what the CFPB database is and what is in it |
| Table and column descriptions | `description` | `date_received DATE,  -- Date the CFPB received the complaint. Use this for "when" questions.` |
| Allowed values | `allowed_values` tests, so dbt has checked them against the data | `submitted_via ... Values: 'Web', 'Referral', 'Phone', ...` |
| Examples | `config.meta.examples`, for columns with too many values to list | `company_name ... e.g. 'EQUIFAX, INC.', ...` |
| 15 metrics | `config.meta.metrics`: each a fixed SQL aggregate | `timely_response_rate: avg(case when timely_response then 1.0 else 0.0 end)` |
| Glossary | `config.meta.glossary` | business terms mapped to columns and values |

The whole context is about 10,650 characters on the full data, the same for every question; with the question and the instructions, the prompt is about 2,500 tokens. It is rendered by s1's `render(db, with_meaning=True)`, so s1 and s2 can't drift apart in anything but the meaning.

## Points to review

- **The about paragraph is out of date.** It says the database "holds a random sample of the complaints". That was true when the pipeline loaded a 1M-row sample, but the benchmark now loads every complaint (`full`). Decided on 2026-12-05: it stays as it is for the re-test on all 150 questions, so s0 to s3 run unchanged. Then it is fixed as a tweak with its own run:
  - the sentence becomes "The database holds every complaint received since December 2011.";
  - the file is s1's [semantic_layer.yml](../s1_clean_tables/dbt/models/semantic_layer.yml), so s1's fingerprint changes too, but s1's context doesn't show the paragraph;
  - s2 and s3 are rerun with `--note "about: every complaint, not a sample"`, and the report's "Tweaks over time" shows what the fix changed, with its noise check.
- The metrics define rates as fractions (0 to 1), but every `rate` question in the benchmark asks for a percentage, and the scorer counts a fraction as a different number. A model that copies a metric as written gets these questions wrong unless it multiplies by 100. The glossary tells it to multiply when a percent is asked for.

## Files

| File | What it does |
|---|---|
| [architecture.yaml](architecture.yaml) | title, author, summary, `tables: s1_clean_tables` |
| [context.py](context.py) | `build_context` = s1's `render(db, with_meaning=True)`; reuses s1's `assumptions` hook |

```bash
uv run python -m architecture.s2_semantic_layer.context --dataset sample
```

## Tweaks

| Change (the `--note`) | Why | Effect |
|---|---|---|
| new branch: a0-a3 recreated as s0-s3, same content | the step-by-step branch | 55% on the first 100 (full · llama3.2, 2026-12-05) |
| about: every complaint, not a sample (planned, after the re-test) | the about paragraph is out of date (above) | |

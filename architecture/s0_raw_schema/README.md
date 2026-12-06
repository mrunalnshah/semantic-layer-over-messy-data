# s0: Baseline - raw schema only

*Author: Mrunal Shah · Builds on: nothing · Tables: `raw` (`raw_complaints`, untouched) · No dbt project, shared prompt*

## Idea

The floor every other architecture has to beat. The data is exactly what the CFPB publishes, loaded as text, and the LLM is told nothing but the table's schema. Whatever s0 answers correctly, the LLM manages with no help. What another architecture scores above s0 is what that architecture is worth.

## How it answers

s0 adds the whole query path, so every box is new (yellow). Each later step's diagram, and the finished design, are in [docs/design.md](../../docs/design.md#step-by-step).

```mermaid
flowchart LR
    Q(["question"]) --> CTX["context<br/>CREATE TABLE raw_complaints"]:::added
    CTX --> LLM["LLM writes SQL<br/>Llama 3.2 3B"]:::added
    LLM --> CHK["check SQL<br/>SQLGlot"]:::added
    CHK --> RUN["run SQL<br/>DuckDB, read-only"]:::added
    RUN --> A(["answer"])
    RAW[("raw_complaints<br/>every column text")]:::store -.-> CTX
    RAW -.-> RUN
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
    classDef store fill:#dbeafe,stroke:#1d4ed8,color:#111
```

## Results

On all 150 questions (full data, llama3.2, run `20261206T002331Z`): **16%** (24 of 150), with 76% of its SQL running. That is 22% on the first 100 questions (messy data) and 4% on the 50 real-user questions. Most failures are SQL that runs and returns the wrong answer (90 of 126). Every number, question by question: [results/REPORT.md](../../results/REPORT.md).

## What the LLM sees

The whole context, identical for every question:

```sql
CREATE TABLE raw_complaints (
  "Date received" VARCHAR,
  "Product" VARCHAR,
  "Sub-product" VARCHAR,
  "Issue" VARCHAR,
  "Sub-issue" VARCHAR,
  "Company public response" VARCHAR,
  "Company" VARCHAR,
  "State" VARCHAR,
  "ZIP code" VARCHAR,
  "Tags" VARCHAR,
  "Submitted via" VARCHAR,
  "Date sent to company" VARCHAR,
  "Company response to consumer" VARCHAR,
  "Timely response?" VARCHAR,
  "Complaint ID" VARCHAR
);
```

Every column is `VARCHAR` because [pipeline/load.py](../../pipeline/load.py) reads the CSV with `all_varchar`, so no value is lost or guessed during loading. The column names are the CSV's own.

## What the LLM has to work out alone

Nothing in the context mentions these, and the benchmark has questions about each:

| Messy-data problem | Example | Benchmark category |
|---|---|---|
| Every value is text | dates are `'2024-01-05'` strings; date math needs a cast | `time`, `date_math` |
| Yes/No text instead of booleans | `"Timely response?" = 'Yes'` | `boolean_text`, `rate` |
| Categories renamed in 2017 and 2023 | one product appears under two or three names across the years | `renamed_category` |
| Several values in one field | `Tags` = `'Older American, Servicemember'` | `multi_value` |
| Blanks and missing values | empty strings, no state, masked ZIPs like `'021XX'` | `missing_values`, `location` |
| Company names as legal names | `'EQUIFAX, INC.'`, not "Equifax" | `company_name` |
| Business terms with no column | "relief", "closed", "in progress" | `business_metric` |
| Facts that aren't in the data | which states make up the South | `external_knowledge` |
| Judgment words with no column | "serious", "safest", "last year", "the big banks": their meaning is written down in [definitions/](../../definitions/README.md), which s0 can't read | `judgment` (and any case with `needs`) |
| Several questions in one | "how many ..., and which 3 ...?": every part must be answered | `multi_part`, `dependent_part` |

The last two rows come from the real-user questions (q101 to q150). s0 to s3 aren't expected to do well on them: s4 (definitions) and s6 (the question plan) are built for them.

## Files

| File | What it does |
|---|---|
| [architecture.yaml](architecture.yaml) | title, author, summary, `tables: raw` |
| [context.py](context.py) | `build_context`: one `CREATE TABLE` built from `DESCRIBE raw_complaints` |

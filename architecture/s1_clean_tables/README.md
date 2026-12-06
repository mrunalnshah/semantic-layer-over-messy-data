# s1: Clean star schema (names and keys only)

*Author: Mark Wagh · Builds on: s0 · Tables: `self` (its dbt project, built into schema `s1_clean_tables`) · Shared prompt*

## Idea

Fix the messy data before the LLM sees it, and give it a clean star schema with readable names, real types and explicit keys. The context has the tables' names, types and keys and nothing else. It has no descriptions, allowed values, metrics or glossary; [s2](../s2_semantic_layer/) adds those. So s1 minus s0 measures what cleaning and modelling alone are worth, and s2 minus s1 measures what the semantic layer adds on top.

## How it answers

What s1 adds to [s0](../s0_raw_schema/) is in yellow. Every step's diagram, and the finished design: [docs/design.md](../../docs/design.md#step-by-step).

```mermaid
flowchart LR
    RAW[("raw_complaints")]:::store --> DBT["dbt build<br/>13 cleaning rules, rename seeds,<br/>55 data tests"]:::added
    DBT --> STAR[("clean star schema<br/>fct_complaints + 4 dimensions")]:::added
    Q(["question"]) --> CTX["context<br/>CREATE TABLEs: names, types, keys"]:::added
    STAR -.-> CTX
    CTX --> LLM["LLM writes SQL"] --> CHK["check SQL"] --> RUN["run SQL"] --> A(["answer"])
    STAR -.-> RUN
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
    classDef store fill:#dbeafe,stroke:#1d4ed8,color:#111
```

## Results

On all 150 questions (full data, llama3.2, run `20261206T002331Z`): **22.7%** (34 of 150), +6.7 points over s0, with 80% of its SQL running. That is 30% on the first 100 questions and 8% on the 50 real-user questions. Question by question it won 17 and lost 7 against s0, which is **within noise** (a 6.4% chance of luck), so the gain isn't claimed as progress. It is still built on, because accuracy decides that ([docs/design.md](../../docs/design.md#judging-a-step)). Every number: [results/REPORT.md](../../results/REPORT.md).

## What the LLM sees

`CREATE TABLE` statements for the five tables in [dbt/models/semantic_layer.yml](dbt/models/semantic_layer.yml). Column types come from the live database (`DESCRIBE`), and the keys come from that file's dbt tests (`unique` + `not_null` gives `PRIMARY KEY`, and `relationships` gives `REFERENCES`):

```sql
CREATE TABLE fct_complaints (
  complaint_id BIGINT PRIMARY KEY,
  date_received DATE,
  ...
  company_id INTEGER REFERENCES dim_company(company_id),
  product_id INTEGER REFERENCES dim_product(product_id),
  ...
  timely_response BOOLEAN,
  is_servicemember BOOLEAN,
  is_older_american BOOLEAN
);

CREATE TABLE dim_company (
  company_id INTEGER PRIMARY KEY,
  company_name VARCHAR UNIQUE,
  is_credit_bureau BOOLEAN
);
-- ... dim_product, dim_issue, dim_location
```

## Tables

```mermaid
flowchart LR
    RAW[("main.raw_complaints<br/>all text, as published")] --> STG["stg_complaints<br/>(view)"]
    STG --> INT["int_complaints_mapped<br/>(view)"]
    SEEDS[["seeds: product_map, sub_product_map,<br/>issue_map, us_states"]] --> INT
    INT --> FCT["fct_complaints"]
    INT --> DC["dim_company"]
    INT --> DP["dim_product"]
    INT --> DI["dim_issue"]
    SEEDS --> DL["dim_location"]
```

| Model | What it fixes |
|---|---|
| [stg_complaints](dbt/models/staging/stg_complaints.sql) | One row per raw complaint, with ten numbered rules (R1 to R10): real types (IDs, dates), trimmed text with blanks as NULL, company names with stray spaces collapsed, the one state that is spelled out turned into its code, ZIPs split into real 5-digit codes and a 3-digit prefix (CFPB masks some), Yes/No as booleans, `Tags` as two flags, and days from receipt to company (NULL when "sent" before received). |
| [int_complaints_mapped](dbt/models/intermediate/int_complaints_mapped.sql) | Maps product, sub-product and issue names that CFPB renamed in 2017 and 2023 to the current names, so a question about a product covers every year. The raw names stay in `_raw` columns for auditing. |
| [fct_complaints](dbt/models/marts/fct_complaints.sql) | One row per complaint: keys to the four dimensions, plus every measure and flag. |
| [dim_company](dbt/models/marts/dim_company.sql), [dim_product](dbt/models/marts/dim_product.sql), [dim_issue](dbt/models/marts/dim_issue.sql), [dim_location](dbt/models/marts/dim_location.sql) | Each name stored once. `dim_company` flags the three credit bureaus. `dim_location` adds state name, type and Census region and division from `us_states`. |

The mappings are seeds you can read and review in [dbt/seeds/](dbt/seeds/), and every rule in the SQL is commented with the problem it fixes. On the full data, `dbt build` runs 66 seeds, models and data tests, all passing, in about 30 s. The tests include the allowed values and join keys declared in `semantic_layer.yml`, plus two checks: that no complaint is dropped or duplicated, and that the sub-product map has no duplicates.

## Files

| File | What it does |
|---|---|
| [architecture.yaml](architecture.yaml) | title, author, summary, `tables: self` |
| [dbt/](dbt/) | the dbt project; the pipeline builds it with the shared [profiles.yml](../profiles.yml) |
| [dbt/models/semantic_layer.yml](dbt/models/semantic_layer.yml) | the meaning of the five tables (descriptions, allowed values, metrics, glossary). dbt checks it; s1 shows only its names and keys; s2 shows all of it |
| [semantic_layer.py](semantic_layer.py) | reads that file, and `validate()` checks every table and column it names exists and every metric's SQL runs |
| [context.py](context.py) | `build_context` (names and keys), the `validate` hook (the check above, run after each build), the `assumptions` hook (tells chat users that renamed categories were mapped), and `render()`, which s2 reuses |

Build and look at it:

```bash
uv run python -m pipeline --architecture s1_clean_tables --dataset sample
uv run python -m architecture.s1_clean_tables.context --dataset sample
```

# s5: Ready tables for the hard words

*Author: Mrunal Shah · Builds on: [s4](../s4_definitions/) · Tables: its own (`s5_ready_tables`): views of s1's tables, plus ready tables · Shared prompt · Pipeline: `repair: 1`*

## Idea

s4 told the model what the vague words mean, but the model had to put the SQL together, and it often couldn't. A time word needed a `WITH last_day` query and a join, and the model dropped one of them in 9 queries. A ranking of companies takes about 8 steps. s5 does that work ahead of time, in tables, so the model's SQL stays short.

- **Every complaint carries what the words need.** s5's `fct_complaints` is s1's, plus each complaint's severity (`severity_tier`, `severity_rule`) and a yes/no column for each time word (`in_last_year`, `in_last_12_months`, ...). "Serious complaints last year" becomes `WHERE f.severity_tier = 'high' AND f.in_last_year`.
- **Two ready rankings.** `company_severity` holds each company's share of serious complaints per time window and product, with the 500-complaint minimum applied and its worst and safest rank ready. `serious_issues` ranks the serious issue types by how often they are filed. The ranking questions then need one short `SELECT`.
- **The definitions point to them.** The words are found as in s4, with the same approved meanings. Only their SQL changes ([terms_sql.yaml](terms_sql.yaml)). Code fills in what that SQL needs from the question: the time window, and which form of "the worst" (one product, no product named, or "Is A or B worse?").
- **Every rule comes from [definitions/terms.yaml](../../definitions/terms.yaml)**, never from benchmark questions. The tests rebuild each ready column and table from the raw table with terms.yaml's own SQL, and they match exactly on the full data.

The dimensions are views of s1's tables, not copies, and s1 must be built first (decided 2026-12-06). If s1 is rebuilt, rebuild s5 too: `uv run python -m pipeline --architecture s5_ready_tables --rebuild`.

## How it answers

What s5 adds to [s4](../s4_definitions/) is in yellow. Every step's diagram, and the finished design: [docs/design.md](../../docs/design.md#step-by-step).

```mermaid
flowchart LR
    S1[("s1's clean tables")] --> DBT["dbt build<br/>ready columns and tables"]:::added
    DEF[("definitions")] --> DBT
    DBT --> READY[("s5's tables<br/>complaints with severity and time columns,<br/>company_severity, serious_issues")]:::added
    Q(["question"]) --> FIND["find the defined words · s4"]
    FIND --> CTX["context · s5's tables, plus each word's<br/>meaning and short SQL on them"]:::added
    READY -.-> CTX
    CTX --> LLM["LLM writes SQL"] --> CHK["check SQL"] --> RUN["run SQL"] --> A(["answer"])
    READY -.-> RUN
    CHK -->|"unusable"| FIX["repair · s3"]
    RUN -->|"error"| FIX
    FIX --> LLM
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
```

## Results

One run on the 150 questions (full data, llama3.2, run `20261206T135814Z`, [results/REPORT.md](../../results/REPORT.md)):

- **39.3%, 0.7 points below s4.** It won 8 questions and lost 9, so the change is within noise. On the real-user questions it gets 10%, the same as s4.
- **The model used the ready parts.** In the 48 questions that need a definition, the final SQL used a time column 19 times, `company_severity` 11 times, `serious_issues` 8 times and `severity_tier` 7 times. The `last_day` errors are gone, and unknown columns on those 48 fell from 22 to 15.
- **But the mistakes moved.** Questions that need a definition: 5 right, as in s4 (3 won, 3 lost). Severity and ranking: still 0 of 19. The new failures:
  - **Joins and aliases:** `c.company_name` with no join to `dim_company`, `product` read from `fct_complaints` (it is in `dim_product`), the metric name `complaint_count` used as a column, and a yes/no time column compared with a date.
  - **Ranking queries that ran but returned too many rows.** The model added joins the ready table didn't need: joining `dim_product` on the product name repeats each row once per sub-product, and joining the two ready tables mixes them.
  - **One mistake of mine:** the SQL for "the most serious complaints" ends in `LIMIT 3`, but the definition asks for one pair when the question says "the most serious complaint" (q126 returned 3 rows).
  - **q107's reply never ended.** Both replies hit the 2,048-token cap, and s4's right answer was lost.
- **Several parts: 1 of 13** (s4: 0), and 4 of their 27 parts right (s4: 2).
- **Questions without a defined word: 54 of 102** (s4: 55), with 5 won and 6 lost. Every prompt changed, since all of them show s5's tables.
- **Cost:** 4,657 tokens read per question, against s4's 3,681; a median of 11.8 seconds per question (s4: 9.5). The run took 55 minutes.

The hypothesis, checked:
- Time words should work now: only in part. The join they needed is gone, but simple one-part questions went from 5 to 4.
- Some ranking questions should work: no. 0 of 19. The ranking SQL now runs, but returns extra rows or the wrong columns.
- Every question can change: yes, 5 won and 6 lost without a defined word, within noise.
- What it shows: the meanings and the hard SQL are now in place and correct. What fails is how the 3B model puts even a short query together: joins, aliases and how many rows come back. s6 (code builds the answer from a plan) and s8 (checks the result, such as its row count) aim at exactly that.

Measured before the run, on the full data:
- **The ready columns and tables match the definitions exactly.** Each time column keeps the same complaints as terms.yaml's SQL on the raw table. Every complaint's severity matches, for every year, so s4's gap before 2018 is gone. The worst and safest 3 companies per product, the 4 products a ranking uses, and the top serious issues all match a ranking recomputed from the raw table.
- **The build takes 18 seconds** and adds 0.3 GB to the database.

## Hypothesis

- **Time words should work now.** 45 of the 48 questions that need a definition have a time word, and s4 got only 3 of them right. 27 have a time word and no severity or ranking word. A ready yes/no column leaves nothing to drop.
- **Some ranking questions should work.** 19 need the severity rating or a ranking, and s4 got none. The SQL is now one short query on `company_severity` or `serious_issues`. But 5 of the 19 have several parts, which s6 handles, and the model still has to pick the product name and copy the right columns.
- **Every question can change, not only those with a defined word.** The prompt now shows s5's tables to every question: 2 more tables and 8 more columns, about 770 more tokens. That can distract the model from s4's right answers, and the [order effect](../../docs/design.md#the-order-effect) moves a few answers too. Expected: a few lost, within noise.
- **What it costs:** a longer prompt for every question, an 18-second build, and 0.3 GB. No extra LLM call.

## What the LLM sees

s4's context with s5's tables (s1's semantic layer, plus [dbt/models/ready_tables.yml](dbt/models/ready_tables.yml)), then the definitions of the words found. Print it with `uv run python -m architecture.s5_ready_tables.context --dataset sample "Which mortgage companies are the safest?"`. The end of the prompt for that question:

```text
-- "serious": A complaint whose Issue and Sub-issue pair is rated high in issue_severity.csv: ...
--   SQL: f.severity_tier = 'high'
-- "the safest": The other end of the same ranking: the lowest share of serious complaints first. ...
--   SQL: SELECT cs.company_name, cs.high_pct, cs.complaints FROM company_severity cs WHERE cs.time_window = 'last 3 years' AND cs.product = <the product, as in dim_product.product> AND cs.safest_rank <= 3 ORDER BY cs.safest_rank
```

## Points to review

- **`LIMIT 3` in "the most serious complaints".** The definition says one pair when the question asks for "the most serious complaint", 3 for "complaints" or "problems". The SQL should leave the number to the question, as s4's did. Not changed, since each step runs once.
- **Joins the ready tables don't need.** Their SQL could say so ("no join needed: company_severity already holds the names"). Not tried, for the same reason.
- **The prompt grows for every question**, by about 770 tokens, even when no ready table is needed. Showing the ready tables only when a word needs them would keep s4's prompt for the rest. Not done, to keep one change per step.
- **"Is A or B worse?"** compares the named companies over all their complaints, with no minimum, as terms.yaml says. So it reads `fct_complaints`, not `company_severity`, which holds only companies with 500 complaints.
- **Placeholders the model fills in.** The SQL says `<the product, as in dim_product.product>` and `<the companies named>`, because picking those names is the model's job until s7 matches names.
- **s5 doesn't track s1's builds.** Its build is current while its own dbt project is unchanged, so a rebuild of s1 needs a rebuild of s5 by hand. s1 is frozen for the deadline.

## Tweaks

| Change (the `--note`) | Why | Effect |
|---|---|---|
| first version | ready severity and time columns, and two ready rankings, for the hard words | 39.3%, −0.7 points from s4 (8 won, 9 lost, within noise) |

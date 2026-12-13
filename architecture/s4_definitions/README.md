# s4: Definitions of vague words

*Author: Mrunal Shah · Builds on: [s3](../s3_sql_repair/) · Tables: `s1_clean_tables`, plus the `definitions` schema · Shared prompt · Pipeline: `repair: 1`*

## Idea

Real users ask with words that have no single meaning in the data: "last year", "serious", "the safest companies". The LLM has to guess, and each guess gives a different answer. People decided what each word means ([definitions/terms.yaml](../../definitions/terms.yaml)). s4 tells the LLM those meanings.

- **Code, not the LLM, finds the words.** Each term lists how questions put it (`says`). A term is found when one of those phrases is in the question, as whole words.
- **Each word found goes into the prompt** with its approved meaning and SQL written for s1's clean tables ([terms_sql.yaml](terms_sql.yaml)). Only the SQL is rewritten, because terms.yaml's SQL reads the raw table.
- **Some words bring others**, as terms.yaml defines them. "The safest" is defined through "serious". A ranking of companies needs the 500-complaint minimum. Serious complaints with no time named use the last 3 years.
- **When a word needs the severity rating**, the prompt also shows the `issue_severity` table, and s4's SQL may read it (`definitions: true` in [architecture.yaml](architecture.yaml)).
- **A question without a defined word gets s3's context**, unchanged.

A vague word that has no definition isn't caught here. s6's plan lists such words.

## How it answers

What s4 adds to [s3](../s3_sql_repair/) is in yellow. Every step's diagram, and the finished design: [docs/design.md](../../docs/design.md#step-by-step).

```mermaid
flowchart LR
    Q(["question"]) --> FIND["find the defined words<br/>in the question (code)"]:::added
    FIND --> CTX["context · s3, plus each word's<br/>approved meaning and SQL"]:::added
    CTX --> LLM["LLM writes SQL"] --> CHK["check SQL"] --> RUN["run SQL"] --> A(["answer"])
    CHK -->|"unusable"| FIX["repair · s3"]
    RUN -->|"error"| FIX
    FIX --> LLM
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
```

## Results

One run on the 150 questions (full data, llama3.2, run `20261206T035801Z`, [results/REPORT.md](../../results/REPORT.md)):

- **40.0%, the same as s3.** It won 6 questions and lost 6, so the change is within noise.
- **On the 48 questions that need a definition: 5 right, s3 had 3** (10% against 6%). All 5 are simple, one-part questions: "last month", "crypto", "still open", "the credit bureaus this year" and "last year". It won 4 and lost 1 (q123).
- **Severity and ranking questions: 0 of 19**, as for s3. **Several parts: 0 of 13** (s3: 1, lost on q141).
- **Time words often broke the SQL.** Their SQL reads `last_day.d`, the data's last day, from `WITH last_day AS (...)`. The model often kept `last_day.d` but left out the `WITH`, or the `CROSS JOIN last_day` that brings it in (9 queries; some named it `last_year`). On the 48 questions, unknown columns rose from 6 to 22. Other slips: columns read from the wrong table (`f.issue`), `tier` read without joining the severity table, the alias `p` used as a table, and a made-up table `dim_issue_severity`. Overall, SQL that runs fell from 91% to 77%.
- **Questions without a defined word: 55 of 102, s3 had 57.** Two of them had an extra word found (q057 lost, q084 won). Four flipped even though their prompt was exactly s3's (q043 won; q066, q088 and q094 lost): the [order effect](../../docs/design.md#the-order-effect).
- **Cost:** on the 48 questions, the model read 5,220 tokens per question on average, repairs included (s3: 3,855). The run took 58 minutes, against s3's 33: q110 alone took 11 minutes (below), and the real-user questions needed more repairs.

The hypothesis, checked:
- Most of the gain came from the simple words: yes, all 4 questions won (2 → 5 of 21).
- Little changed on the rest: yes, 0 of 19 severity and ranking questions, and 1 → 0 of 13 with several parts.
- No losses without a defined word: no. 4 lost and 2 won, from extra words found and from the order effect.
- At most +30 points: +0. The right meanings reached the model, but it often couldn't put their SQL together, above all for time words.

Measured before the run:
- **Words found** (against each question's `needs`): exactly right on 144 of the 150 questions. No word is missed (recall 1.00), and 6 questions get an extra one (precision 0.94).
- **The SQL for the clean tables** keeps the same complaints as the approved SQL on the raw table, on the full data, for all 13 words that are filters. The one exception is "serious" before 2018 (below).

## Hypothesis

- **Only questions with a defined word can change.** 48 of the 150 need one, all in the real-users suite. Every other question gets s3's context, so s3's answer.
- **The lookup finds the right words for 144 of the 150 questions.** It misses none (recall 1.00). Six questions get an extra word (precision 0.94): see the points to review.
- **s3 got 3 of those 48 right**, so up to 45 are open: at most +30 points.
- **Most of the gain should come from the simple words.** 21 of the 48 have one part and need only a time word ("last year", "this year") or a simple filter ("the big banks", "money back", "still open", "crypto"). The definition hands the model a ready condition.
- **Little should change on the rest.** 19 need the severity rating or a ranking rule, and a ranking takes about 8 SQL steps (join the rating, keep 3 years, apply the minimum, compute the shares, rank). A 3B model rarely writes that right, which is what s5's ready tables are for. 13 have several parts, which s6 handles.
- **It shouldn't lose questions without a defined word.** They get s3's exact context, so s3's answer. Replies with the same prompt can still vary a little between runs: in iteration 0, s1 gave a different query to 1 of 92 unchanged questions.
- **What it costs:** a longer prompt on about a third of the questions. No extra LLM call.

## What the LLM sees

s3's context, then the definitions of the words found. Print it with `uv run python -m architecture.s4_definitions.context --dataset sample "How many complaints did the big banks get last year?"`. The end of the prompt for that question:

```text
-- Approved definitions of words in this question. They were decided by people;
-- where they differ from the glossary above, use these. Their SQL names the tables
-- f = fct_complaints, c = dim_company, p = dim_product, i = dim_issue, s = issue_severity.
-- Time windows count back from the data's last day, never from today:
--   WITH last_day AS (SELECT max(date_received) AS d FROM fct_complaints)

-- "last year": The calendar year before the one the data ends in. The data ends on 2026-11-09, so last year is 2025.
--   SQL: year(f.date_received) = year(last_day.d) - 1
-- "the big banks": The four largest US banks by assets: JPMorgan Chase, Bank of America, Wells Fargo and Citibank, filed as 'JPMORGAN CHASE & CO.', 'BANK OF AMERICA, NATIONAL ASSOCIATION', 'WELLS FARGO & COMPANY' and 'CITIBANK, N.A.'.
--   SQL: c.company_name IN ('JPMORGAN CHASE & CO.', 'BANK OF AMERICA, NATIONAL ASSOCIATION', 'WELLS FARGO & COMPANY', 'CITIBANK, N.A.')
```

For "Which mortgage companies are the safest?" it also shows the `issue_severity` table, how to join it, and the meanings of "in the last 3 years", "serious", "the safest" and the 500-complaint minimum.

## Points to review

- **Time words need a join the model drops** (9 queries, see Results). The SQL could avoid the join, e.g. `year(f.date_received) = (SELECT year(max(date_received)) FROM fct_complaints) - 1`. Not tried, since each step runs once. s5's ready tables can hold the time windows instead.
- **q110's reply never ended.** On "How many servicemembers complained about their mortgage last year?", the model repeated itself without end. s4's first run hung on it for 90 minutes and was stopped there (kept in results/runs, marked incomplete). Every reply is now capped at 2,048 tokens (shared, [query/llm.py](../../query/llm.py)). Before the cap, no question's replies came to more than 904 tokens, so no earlier answer changes. In the full run, both of q110's replies hit the cap, and it failed after 642 seconds.
- **The order effect.** 4 of the questions with exactly s3's prompt flipped, because a reply also depends on the question before it ([docs/design.md](../../docs/design.md#the-order-effect)).
- **The extra words.** Most are harmless:
  - q040, q057 and q084 name the three credit bureaus, and the definition gives their names as filed, which helps.
  - q100 asks what is "still in progress", which is the defined phrase for `still_open`.
  - q143 ranks the 4 big banks, which all have far more than 500 complaints, so the minimum changes nothing.
  - q083 may be hurt: "virtual currency" is part of a product's name there, and the definition points to the sub-product alone.
- **Old issue names.** s1's `dim_issue` holds today's issue names, while `issue_severity` is keyed by the names as filed. Rating complaints through `dim_issue` misses 11,002 serious complaints, all filed from 2013 to 2017 (2.6% of all serious complaints). From 2018 on it rates serious complaints exactly, and every severity question in the benchmark asks about 2020 or later. In the last 3 years, 359 medium complaints (prepaid card issues) find no rating, which can shift a medium share used to break ties. s5's ready tables add the rating when the tables are built, which removes this gap.
- **terms.yaml lives outside this folder**, so s4's fingerprint doesn't cover it. Each run file saves the context of every question, which shows the meanings used.
- **A question that sets its own minimum.** "Among companies with at least 10,000 complaints" (q049) defines its own ranking, so s4 adds neither the 500 minimum nor the 3-year window. terms.yaml's wording would add the window; the frozen case covers all years. A note for the benchmark review.

## Tweaks

| Change (the `--note`) | Why | Effect |
|---|---|---|
| first version | the approved meanings of 18 vague words, found by code | 40.0%, +0.0 points over s3 (6 won, 6 lost, within noise) |

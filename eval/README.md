# Benchmark

The benchmark measures how often each [architecture](../architecture/README.md) gets a question about the CFPB data right. It uses a fixed set of 150 questions, frozen data, written-down definitions and one LLM. Everything that decides a score is fixed and versioned, so runs by different people, on different days, after different tweaks, can be compared.

The questions come in two sets:

- **Messy data** (q001–q100): one question each about a mess in the data, such as renamed products, dates stored as text or masked ZIP codes.
- **Real users** (q101–q150): questions worded the way people ask them. They use nicknames ("Chase"), relative time ("last year"), judgment words ("serious", "safest") and several questions in one. 48 of them use a vague word whose one meaning is written down in [definitions/terms.yaml](../definitions/terms.yaml). 13 have several parts, and a question passes only when every part is answered.

```bash
uv run python -m pipeline                          # once: load the full data and the definitions, build every architecture
uv run python eval/run.py --note "what changed"    # every architecture on all 150 questions
```

Then read [results/REPORT.md](../results/REPORT.md).

## How it works

```mermaid
flowchart LR
    C["cases.yaml<br/>question + gold SQL per part<br/>(raw table + definitions)"] --> F["freeze.py"]
    D[("raw_complaints<br/>+ dataset fingerprint")] --> F
    DEF[("definitions.*<br/>+ definitions fingerprint")] --> F
    F --> A["answers/&lt;dataset&gt;.json<br/>frozen results"]
    C --> R["run.py"]
    ARCH["architecture/*"] --> R
    R -->|"ask() per question,<br/>router bypassed"| Q["context → LLM → SQL<br/>→ checks → DuckDB"]
    Q --> S["score.py<br/>compare values"]
    A --> S
    S --> J["results/runs/*.json"]
    J --> REP["report.py<br/>results/REPORT.md"]
    J --> PF["promptfoo viewer"]
```

1. Every **case** is a question with **gold SQL** written against the untouched `raw_complaints` table, plus, for words like "serious", the approved definitions tables (schema `definitions`, loaded from [definitions/](../definitions/)). A question that asks several things has gold SQL for each **part**. Gold SQL never touches an architecture's tables, so the same answer applies to every architecture, whatever it does to the data.
2. **`freeze.py`** runs each gold SQL once per dataset and stores the result with the dataset's and the definitions' fingerprints. These are the **frozen answers**: 164 of them for the 150 questions.
3. **`run.py`** asks each architecture every question through the same `ask()` the chat app uses, with the router skipped because every case is a data question. It **scores the result's values**, never the SQL text, against the frozen answer of every part, and saves everything to a run file.
4. **`report.py`** turns all run files into `results/REPORT.md`.

## Files

| File | What it does |
|---|---|
| [cases.yaml](cases.yaml) | the 150 questions: gold SQL (or parts), categories, question set, definitions needed, notes |
| [answers/](answers/) | frozen answers, one file per dataset, each with the dataset and definitions fingerprints and every gold SQL's hash |
| [benchmark.py](benchmark.py) | loads cases and answers; refuses answers for other data or definitions, or for a case edited since it was frozen |
| [freeze.py](freeze.py) | computes and stores the frozen answers |
| [score.py](score.py) | what "correct" means, and the failure types |
| [run.py](run.py) | runs the benchmark, writes run files, regenerates the report |
| [report.py](report.py) | writes `results/REPORT.md`, with each step's questions won and lost against the step it builds on and McNemar's noise check; `--show` prints one recorded answer in full |
| [test_benchmark.py](test_benchmark.py) | pytest smoke checks (CI); they never gate on a score |
| [test_score.py](test_score.py) | the scoring rule, one worked example per promise |
| [test_report.py](test_report.py) | the report's noise check: questions won and lost, McNemar's exact test |
| [test_cases_file.py](test_cases_file.py) | how `cases.yaml` is read: parts, question sets, definition terms |
| [test_pipeline_steps.py](test_pipeline_steps.py) | the pipeline switches and the repair step, with a fake LLM |
| [test_fresh_start.py](test_fresh_start.py) | the model reload before each architecture, with a fake Ollama |
| [run_promptfoo.py](run_promptfoo.py), [promptfoo_provider.py](promptfoo_provider.py), [promptfoo_assert.py](promptfoo_assert.py) | a promptfoo view of saved runs |

## Datasets and fingerprints

| Dataset | CSV | Rows | Used for |
|---|---|--:|---|
| `full` | `data/complaints.csv`, not in git (about 5.8 GB) | every complaint in the snapshot (19,028,339) | the research numbers, run locally |
| `sample` | [data/sample.csv](../data/sample.csv), committed | 500 | CI and quick checks |

Pick one with `--dataset` or `CFPB_DATASET`; the default is `full`. Each dataset has its own DuckDB file (`data/cfpb_<dataset>.duckdb`).

When the pipeline loads a CSV it records a **dataset fingerprint**: the start of the file's SHA-256, plus which rows were kept. Each frozen answers file holds the fingerprint it was computed on, and the benchmark refuses to score against any other data. In practice:

- **Everyone running `full` needs the same CSV.** The committed `answers/full.json` is for fingerprint `aeee4c55248bc220-all`: the snapshot whose newest complaint was received on 2026-11-09. Copy that file from a teammate rather than downloading a new one. CFPB's file grows every day, and a new download gets refused.
- **Moving to a new snapshot on purpose**: load it (`python -m pipeline --refresh`), run `freeze.py --dataset full --force`, rerun every architecture, and commit all of it together. Runs on the old snapshot stay in the report as a separate group.
- **CI numbers and local numbers never mix.** CI runs `sample` with a 1B model; research runs use `full` and the 3B model. The report compares runs only within one dataset, fingerprint, model and set of cases.
- **Git must not change the sample's bytes.** The fingerprint is of the file's exact bytes, so [.gitattributes](../.gitattributes) stops git from converting `data/sample.csv`'s line endings. Otherwise a Windows clone (CRLF) and CI or a Mac (LF) would hold two fingerprints for the same 500 rows. If you replace the sample, refreeze its answers: `freeze.py --dataset sample --force`.

The pipeline also loads every `definitions/*.csv` into schema `definitions` of each dataset's database, and records a **definitions fingerprint** of those files (line endings ignored). Gold SQL reads them, so a changed definition changes answers without any gold SQL changing. The frozen answers hold the definitions fingerprint, and the benchmark refuses to score if the loaded definitions differ from it or from the files in `definitions/`. The answers in `answers/` are for definitions `fbab4463c7c76335`, the draft of 2026-12-05.

## Cases

```yaml
- id: q064
  question: On average, how many days pass between the CFPB receiving a complaint and sending it to the company?
  categories: [average, date_math, missing_values]
  gold_sql: |
    SELECT avg(date_diff('day', CAST("Date received" AS DATE), CAST("Date sent to company" AS DATE)))
    FROM raw_complaints
    WHERE CAST("Date sent to company" AS DATE) >= CAST("Date received" AS DATE)
  notes: Excludes complaints "sent" before they were received (a data error; the delay is meaningless).
```

A question that asks several things has `parts` instead of `gold_sql`:

```yaml
- id: q138
  question: How many complaints did Wells Fargo get last year, and what were its 3 most common issues?
  categories: [count, ranking, company_name, time, multi_part]
  suite: real_users
  needs: [last_year]
  parts:
    - ask: How many complaints did WELLS FARGO & COMPANY get last year?
      gold_sql: |
        WITH last_day AS (SELECT max(CAST("Date received" AS DATE)) AS d FROM raw_complaints)
        SELECT count(*) FROM raw_complaints CROSS JOIN last_day
        WHERE "Company" = 'WELLS FARGO & COMPANY' AND year(CAST("Date received" AS DATE)) = year(last_day.d) - 1
    - ask: What were the 3 most common issues in WELLS FARGO & COMPANY's complaints last year?
      gold_sql: |
        ...
```

| Field | |
|---|---|
| `id` | `q` and three digits; never reused, even after a case is deleted |
| `question` | how a user would ask it. Don't name tables, columns or raw values a user wouldn't know |
| `categories` | one or more skills the question tests (list below); the report breaks accuracy down by them. A case with parts has `multi_part`, and `dependent_part` when a later part needs an earlier part's answer ("in that state") |
| `suite` | optional, the question set: `messy_data` (the default) or `real_users` |
| `needs` | optional, the terms of [definitions/terms.yaml](../definitions/terms.yaml) whose meaning the gold SQL follows (`last_year`, `serious`, ...). Loading refuses a term the file doesn't define |
| `gold_sql` | DuckDB SQL reading only `raw_complaints` and the definitions tables, always with their schema (`definitions.issue_severity`). Any cleaning the question needs happens inside it |
| `parts` | instead of `gold_sql`, two or more parts, each with `ask` (the part spelled out, for people reading the case) and its own `gold_sql`. The LLM only ever sees `question` |
| `ordered` | optional, `true` when row order is part of the answer (no case uses it yet); on the part, for a case with parts |
| `notes` | optional: the choice the gold SQL makes where the question leaves one open |

Each part's frozen answer is stored under `<id>.<n>` (`q138.1`, `q138.2`); a one-part case's under its id.

Conventions the gold SQL follows unless a question says otherwise (also at the top of `cases.yaml`):

- A vague word means what [definitions/terms.yaml](../definitions/terms.yaml) says, and the case lists it under `needs`. Relative time ("last year", "these days") counts back from the last day in the data (2026-11-09 now), never from today, so the answers don't change with the day the benchmark runs.
- A question that names no time covers all the data, except questions about serious complaints or rankings of companies by a share, which use the last 3 years.
- Percentages are 0 to 100: a question asking for a percentage wants `97.5`, not `0.975`.
- "Received / filed / submitted in a period" means `Date received` is in that period.
- Data errors are left out where they would distort a figure, such as complaints "sent" to the company before the CFPB received them.
- A question about a product "across all years" covers every name CFPB has used for it, following its 2017 and 2023 renames (old product names, and sub-products that moved between products). Those cases say so in `notes`.
- Census regions are the US Census Bureau's four regions of the 50 states and DC.
- Every top-N query orders all the way down (ties broken by name), so its result is deterministic.

### Add or change a case

1. Add it at the end of the right section of `cases.yaml`, with the next free id. If it uses a vague word, give the word one meaning in `definitions/terms.yaml` (or use the one there) and list it under `needs`.
2. Run the gold SQL by hand on the full data and check the answer is what a careful analyst would say. Keep results small (freezing warns above 200 rows) and deterministic. For a top-N answer, also look at the runner-up: when places N and N+1 are nearly tied, a fair reading of the question could swap them, so change the question.
3. Freeze it on both datasets:
   ```bash
   uv run python eval/freeze.py --dataset full
   uv run python eval/freeze.py --dataset sample
   ```
4. `CFPB_DATASET=sample uv run pytest eval` checks that it is well formed and reproduces its frozen answer.
5. Commit `cases.yaml` and `answers/*.json` together.

Any change to the cases changes the benchmark's hash (`cases_sha`), so the report compares new runs only with each other: rerun every architecture. Write questions for what users ask, never to favour or trap a particular architecture.

### Change a definition

- **A term in `terms.yaml`** (what "last year" means): edit it, then edit the gold SQL of every case that `needs` it, and freeze. The edited gold SQL is what changes the answers; `terms.yaml` itself is read by people (and later by s4), not by gold SQL.
- **A definitions table** (a row of `issue_severity.csv`): edit the CSV, reload it (`uv run python -m pipeline`, or `uv run python -m pipeline.definitions --dataset <name>`), and refreeze both datasets with `--force`. Freezing refuses without `--force`, because the change moves answers whose gold SQL is unchanged.

Either way, rerun every architecture afterwards: the report groups runs by the definitions they were scored against.

## Running

```bash
uv run python eval/run.py                                   # all architectures, full, llama3.2
uv run python eval/run.py -a s2_semantic_layer --note "glossary: added 'relief'"
uv run python eval/run.py --dataset sample --limit 10       # quick check
uv run python eval/run.py --cases q070,q071,q072            # chosen cases (a subset, compared only with the same subset)
uv run python eval/run.py --model llama3.1:8b               # another Ollama model: a separate comparison
```

| Flag | Default | |
|---|---|---|
| `--dataset` | `$CFPB_DATASET` or `full` | which data and frozen answers |
| `-a`, `--architecture` | every architecture | repeatable |
| `--model` | `llama3.2` (`$LLM_MODEL`) | any Ollama model; options are fixed: temperature 0, seed 42, 8k context |
| `--cases`, `--limit` | all 150 | run a subset |
| `--timeout` | 120 | seconds per query before it counts as `timeout` |
| `--note` | | what changed since the last run; shown in the report's history |
| `--results-dir` | `results/` | CI writes to a temporary folder instead |

`run.py` builds an architecture's tables first if its dbt project changed. Each architecture's run is written to `results/runs/<UTC time>_<dataset>_<model>__<architecture>.json`. The file is rewritten after every question, so an interrupted run keeps what it did. It is marked incomplete, and the report leaves it out of comparisons. Commit run files with the change they measure.

**Repeatable replies.** The LLM runs at temperature 0 with a fixed seed, but a reply can still depend on the server's state. Ollama keeps earlier prompts in memory and reuses the start of a new prompt when it matches (its prompt cache). The reused part can differ in the last digits from the prompt computed whole, and where the model's two likeliest next tokens are nearly tied, the reply changes. So `run.py` unloads and reloads the model before each architecture (`llm.fresh_start`), and each architecture starts with an empty cache. The same cases, in the same order, on the same Ollama version and model build, then get the same replies. On 2026-12-04, two full runs an hour apart gave s0 and s1 the same 100 replies each, and two cold-start runs of s2's first 23 questions matched reply for reply. On 2026-12-05, a full rerun gave s0, s1 and s2 the same 100 replies as before, and s3's first try matched s2's reply on all 100 questions. Without the reload, s3, whose first try sends s2's exact prompts, ran right after s2 with those prompts cached, and 5 of its 100 first replies differed from s2's (2026-12-04). A subset (`--cases`, `--limit`) may still differ slightly from the same questions in a full run, because the cache then holds other earlier prompts.

A full run takes a while: the first one (2026-12-04, llama3.2, every row, on a laptop) took 24 minutes for the three architectures, about 6 to 7 minutes each for s0 and s1 and 10 for s2, whose prompts are about ten times longer. Reruns of all four on Ollama 0.40.21 take 46 to 49 minutes: about 8 each for s0 and s1, 14 for s2 and 17 to 18 for s3, which calls the LLM a second time for a fifth of the questions. Those times are for the first 100 questions; with 150, expect about half as long again (not measured yet).

### What a run file records

| Part | Contents |
|---|---|
| settings | run id, note, dataset and fingerprint, definitions fingerprint, when the answers were frozen, model and options, the exact model build (digest, size, quantization) and Ollama version, router bypassed, time limit, benchmark hash, cases run |
| code | git commit, branch, whether the tree was dirty, the **shared-code fingerprint** (the code every architecture shares, from prompt to verdict), Python, DuckDB and SQLGlot versions |
| architecture | name, title, author, summary, tables, **fingerprint** (hash of its folder, and of the folder whose tables it uses), the **pipeline** switches it turned on, and the architecture it `builds_on` |
| prompt | the prompt template, the reply format, and every distinct context the architecture produced |
| per question | verdict, failure type and detail, question set (`suite`) and the definitions it `needs`, `parts`: each part's key, ask, verdict, detail and expected row count, and `parts_passed`; the SQL, the LLM's raw reply, the result's columns, row count and first 5 rows, expected row count (the largest part's), prompt size, prompt and reply tokens, LLM, SQL and total seconds (summed over repair tries), and `attempts`: every failed try before the last one (reply, SQL, failure type, error), when the repair step is on |
| summary | accuracy, valid-SQL rate, accuracy by category, by question set (`by_suite`), by whether a definition is needed (`by_definitions`) and by one part or several (`by_parts`), `parts`: every part counted on its own, failures by type, mean and median latency, mean tokens, and `repair`: how many questions went to the repair step, how many then ran, how many then passed |

To see exactly what the LLM was sent and what it replied for one question (every repair try included):

```bash
uv run python eval/report.py --show results/runs/<run file>.json q070
```

## Scoring

An answer is correct when its result holds the same rows as the frozen answer ([score.py](score.py)). The rule is strict about substance and lenient about presentation:

| Must match | May differ |
|---|---|
| the number of rows | row order, unless the case is `ordered` |
| every value in the gold SQL's columns | column names and column order, and extra columns |
| integers exactly | number types (`2024`, `2024.0`, `'2024'`), dates vs midnight timestamps, whitespace inside text |
| other numbers, to the precision of the less precise side | `97.53` matches a frozen `97.5312`; `97` doesn't match `97.5`, and `0.975` never matches `97.5` |
| | float noise: numbers within one part in a million always match, because SQL computed in `FLOAT`/`REAL` (single precision) is only that exact |
| | NULL and NaN, which DuckDB gives for 0/0 (a share of no complaints): both mean "no value" |

**Questions with several parts.** Each part has its own frozen answer, and each is matched against the answer's result by the rule above. One result can answer several parts, because extra columns are allowed: a total can ride along next to the top company. The question passes only when every part is answered. Architectures s0 to s5 write one SQL per question, so they can rarely answer a question whose parts have different shapes (a count and a top 3). That is what the planned s6 (question plan) is for, and the report shows how many parts each architecture answered.

### Failure types

Every question ends in exactly one outcome:

| Type | Meaning |
|---|---|
| `no_sql` | the LLM's reply contained no SQL |
| `parse_error` | the SQL doesn't parse |
| `not_one_statement` | more or fewer than one SQL statement |
| `not_read_query` | not a read-only query (e.g. `DELETE`, `CREATE`) |
| `table_function` | reads a file or table function instead of a table |
| `unknown_table` | names a table the architecture doesn't have |
| `unknown_column` | names a column its tables don't have |
| `execution_error` | DuckDB rejected the query (types, functions, syntax) |
| `timeout` | the query ran past the time limit |
| `wrong_result` | ran, but the result differs from the frozen answer (for a question with several parts: it answered none of them) |
| `missing_parts` | a question with several parts: the result answered some of them, not all |

"Valid SQL" in the report means the query ran: `wrong_result`, `missing_parts`, or passed.

### Categories

| Category | Cases | First 100 | What it tests |
|---|--:|--:|---|
| `time` | 70 | 34 | dates stored as text: years, months, ranges, weekdays |
| `count` | 60 | 46 | how many rows match |
| `company_name` | 48 | 18 | matching companies by their legal names |
| `filter` | 45 | 24 | conditions on category columns |
| `ranking` | 45 | 12 | top-N, most or least |
| `rate` | 29 | 17 | a percentage or share |
| `group_by` | 21 | 17 | a breakdown into groups |
| `location` | 18 | 15 | state codes, spelled-out territories, military codes, masked ZIPs |
| `renamed_category` | 16 | 16 | products, sub-products or issues CFPB renamed in 2017 and 2023 |
| `judgment` | 15 | 0 | a judgment the data doesn't make by itself: serious complaints, the worst or safest companies |
| `multi_value` | 14 | 7 | a comma-separated list in one column (`Tags`) |
| `multi_part` | 13 | 0 | asks several things at once; it passes only when every part is answered |
| `boolean_text` | 12 | 10 | yes/no stored as text (`Timely response?`) |
| `business_metric` | 9 | 4 | a business definition the question doesn't spell out (closed, relief, ...) |
| `date_math` | 7 | 6 | days between two text dates, including impossible ones |
| `missing_values` | 7 | 7 | blank or NULL fields |
| `average` | 5 | 5 | averages, medians, per-day or per-company figures |
| `dependent_part` | 5 | 0 | a later part depends on an earlier part's answer (that state's, that company's ...) |
| `external_knowledge` | 2 | 2 | needs facts not in the data (e.g. Census regions) |

A case can have several categories, so the counts add up to more than 150.

## The report

`results/REPORT.md` is regenerated after every run (or by hand with `uv run python eval/report.py`). Runs are grouped so that only comparable runs share a leaderboard: same dataset and fingerprint, definitions, model and model build, benchmark hash and set of cases. (After `ollama pull` updates a model, its new build starts a new group.) Within a group, each architecture's latest complete run is compared, with:

- **Leaderboard**: accuracy, accuracy on each question set (messy data · real users), the gain over the s0 baseline and over the step it `builds_on` in percentage points, the pipeline switches it turned on, questions passed, valid-SQL rate, median seconds per question, mean tokens in and out, and the run's note. It warns if the compared runs used different shared code or different Ollama versions. Ollama updates itself on some systems, and a new Ollama version can change replies with the same model build, so rerun the older runs after an update.
- **Against the step it builds on**: for each step, the questions it won (right now, wrong before) and lost (the reverse) against the step it `builds_on`, and the chance of luck from McNemar's exact test on those two counts. Under 5% the change is **beyond noise**; otherwise it is **within noise**, the leaderboard says so, and the gain isn't claimed as progress. Accuracy still decides which step is built on (decided 2026-12-05; [docs/design.md](../docs/design.md#judging-a-step)).
- **Accuracy by question set**: messy data and real users; questions that need a written-down definition and those that don't; one part and several; and every part counted on its own. This shows the scores with and without the questions an architecture can't answer without the definitions.
- **Accuracy by category** and **why answers failed** (counts by failure type).
- **Repair step**, when an architecture switches it on: how many questions went to repair, ran after it, and passed.
- **Question by question**: every case for every architecture; ◆ marks questions the architectures disagree on, and a failed question with several parts shows how many were answered (`1/3`).

After the groups come two sections:

- **Tweaks over time**: each architecture's runs in order, with the accuracy change since its previous run on the same dataset, model and cases, the questions won and lost, and the same noise check. A changed fingerprint means the architecture changed, and the note says how. This is where the effect of each tweak shows.
- **Run history**: every run, incomplete ones included, with its architecture fingerprint, commit and shared code.

## promptfoo viewer

To browse saved runs side by side in promptfoo's web viewer (this needs Node.js for `npx`):

```bash
uv run python eval/run_promptfoo.py eval     # loads the latest comparable runs, like the report
uv run python eval/run_promptfoo.py view     # opens the viewer
```

It replays the run files and never calls the LLM, so its pass/fail is exactly the report's.

## Smoke tests and CI

```bash
CFPB_DATASET=sample uv run pytest eval -s
```

These check the scoring rule against worked examples ([test_score.py](test_score.py)), the report's noise check ([test_report.py](test_report.py)), how `cases.yaml` is read ([test_cases_file.py](test_cases_file.py)), that every case is well formed and reads only the raw table and the definitions, and that the frozen answers match the loaded data and definitions and still reproduce. They also check that every architecture is built, renders its context, and answers three questions end to end. Two files need no Ollama: [test_pipeline_steps.py](test_pipeline_steps.py) checks the pipeline switches and the repair step with a fake LLM, and [test_fresh_start.py](test_fresh_start.py) checks the model reload before each architecture with a fake Ollama. They fail on a broken system, never on a low score.

[CI](../.github/workflows/eval.yml) runs on every push, with the sample and `llama3.2:1b`:

1. load the sample and build every architecture;
2. run the smoke tests;
3. run the first 10 cases of the benchmark for every architecture.

The CI run is uploaded as a build artifact and never committed.

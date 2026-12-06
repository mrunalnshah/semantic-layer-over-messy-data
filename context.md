# Context: Trusted Answers from Messy Data

CS 5130 · Mark Wagh, Mrunal Shah · last updated 2026-12-05

Goal: find out which components make a small local LLM answer questions about messy CFPB complaint data correctly, from simple counts to vague multi-part questions such as "What is the most serious complaint, which companies, which safe companies?". The project builds **one architecture, one component at a time**. Each **step** is a folder in [architecture/](architecture/README.md) (called an "architecture" in the code) that adds one component to the step before it. Every step is scored on the same questions, the same frozen data, the same model and the same SQL path, so a difference in accuracy comes from the component. The finished design, a diagram of every step, where RAG is used, the tools and the metrics: [docs/design.md](docs/design.md).

Status (branch `feature/insight-architecture`, 2026-12-05): steps s0 (raw-schema baseline), s1 (Mark's clean star schema), s2 (Mark's semantic layer), s3 (one SQL repair try), s4 (approved meanings of vague words) s5 (ready tables for the hard words) s6 (the question plan: the model plans, code writes the SQL) s7 (company and issue names matched to the data's) s8 (result checks, with one retry by the model) and s9 (worked examples in the plan prompt) are built, together with the pipeline, the query path and the benchmark. The benchmark is version 2: 150 questions, 50 of them worded the way real users ask (13 with several parts), and written-down definitions loaded into the database. Its answers follow the drafts, frozen on 2026-12-05 for the deadline ([eval/REVIEW.md](eval/REVIEW.md)). On it (Ollama 0.40.21, llama3.2 3B, every row; s0 to s3 in run `20261206T002331Z`, s4 in run `20261206T035801Z`, s5 in run `20261206T135814Z`, s6 in run `20261206T153424Z`, s7 in run `20261206T165647Z`, s8 in run `20261206T185727Z`, s9 in run `20261206T200940Z`), s0 to s9 score 16%, 23% (+7 points, within noise), 34% (+11), 40% (+6), 40% (+0, within noise), 39% (−0.7, within noise), 37% (−2.0, within noise), 39% (+1.3, within noise), 49% (+10.0, beyond noise) and 55% (+6.7, within noise) ([results/REPORT.md](results/REPORT.md)). s3 gets 57% of the first 100 questions but 6% of the real-user questions, nearly all of which need a definition. s4 raises that to 10%, but the model often drops the join that the SQL for a time word needs. s5's ready tables remove that join, yet stay at 10%: the model's mistakes move to joins, aliases and row counts. s6's code-written SQL lifts the real-user questions to 30%, but loses simple messy-data questions whose conditions its form can't hold. s7's name matching lifts real users to 38%. s8's result checks catch code's dropped conditions and lift the score to 49%. s9's worked examples clean up the plans: 55%, the best of all, with real users at 54%. Next, the plan to December 8 ([docs/plan.md](docs/plan.md)): run the final architecture with a bigger model, then make the deck and the report. Each step is judged on accuracy with a noise check ([docs/design.md](docs/design.md#judging-a-step)). A reply can also depend on the question asked before it ([the order effect](docs/design.md#the-order-effect)).

This file tracks where the project stands: tick Progress, add Decisions, close Open questions.

| Looking for | Go to |
|---|---|
| what we're building: the finished design, every step's diagram, where RAG is used, tools, metrics | [docs/design.md](docs/design.md) |
| the plan to December 8: iterations, rules, schedule, the deck and the report | [docs/plan.md](docs/plan.md) |
| how it's built (diagrams, module contracts) | [docs/architecture.md](docs/architecture.md) |
| what an architecture is, and how to add one | [architecture/README.md](architecture/README.md) |
| how it's measured (cases, scoring, running) | [eval/README.md](eval/README.md), [docs/evaluation.md](docs/evaluation.md) |
| the results | [results/REPORT.md](results/REPORT.md) |
| how to run it | [README.md](README.md) |
| how to build it, file by file | [steps.md](steps.md) |

## Data

CFPB Consumer Complaint Database: one CSV, one row per complaint, 18 columns (date, product, issue, company, state, company response, optional narrative, …). It's messy: one wide table, dates and yes/no fields stored as text, many blanks, categories renamed in 2017 and 2023.

- Source: https://files.consumerfinance.gov/ccdb/complaints.csv.zip (refreshed daily)
- The benchmark's snapshot (dataset `full`): the `data/complaints.csv` with fingerprint `aeee4c55248bc220-all`. It has 19,028,339 rows and 15 columns (this export has no narrative column), received 2011-12-01 to 2026-11-09, as recorded in `raw_load_info`. The committed frozen answers are for exactly this file, so share it instead of downloading a new one. Don't `--refresh` mid-experiment.
- Mark's profile ([docs/data.md](docs/data.md)) used the export of 2026-12-01 (19,556,230 rows, up to 2026-11-30). `data/sample.csv` (dataset `sample`, 500 rows, for CI) was drawn from that export.
- The benchmark uses every row; CI uses the sample.

## Decisions

- Raw stays raw: `load.py` copies the CSV untouched, all as text. Every cleaning rule lives in an architecture's dbt project, so there's one place to look.
- One entry point: the UI and the benchmark call only `ask()`.
- ~~Only the context changes between setups~~ Superseded 2026-12-03: only the **architecture** changes between runs. That means its tables, its context, optionally its prompt, and (since 2026-12-04) which shared pipeline steps it switches on. The model and its options, SQL extraction, checks, execution, each step's code, the time limit and scoring are shared.
- The LLM writes plain SQL; the SQL compiler only pulls it out of the reply (decided 2026-11-09). The compiler owns that reply format: the prompt asks for exactly what it parses, so changing the format is a one-file change.
- DuckDB gets a fresh read-only connection per query: generated SQL can't change the data, and dbt can rebuild the database while the app is open.
- Unusable SQL is an answer, not an exception: `ask()` returns an `Answer` with `error` and `error_type` set, so callers handle one type and the benchmark can label errors. Infrastructure failures (Ollama down, no database) still raise, so they can't hide behind a low score.
- The scoring rule exists once (`eval/score.py`), used by the benchmark and by pytest. promptfoo only replays saved runs, so nothing can disagree (2026-12-03).
- promptfoo always starts through `eval/run_promptfoo.py`: it hands promptfoo the project's Python and finds npx on every OS (`uv run npx` fails on Windows), so there is one command for everyone.
- Files are named for their job, not their tool (`sql_checker.py`, not `sqlglot.py`), so swapping a tool doesn't rename a module.
- The download is snapshot-pinned: `pipeline.download` skips if `data/complaints.csv` exists; a new snapshot needs `--refresh`. It resumes interrupted downloads (HTTP Range) and retries with growing waits (decided 2026-12-02).
- Load a random sample, not the first rows: the CSV is newest-first, so its head hides the 2017/2023 renames. The sample is `ORDER BY hash(Complaint ID, seed) LIMIT n`: exact and repeatable on any machine (2026-12-02). Since 2026-12-03 the benchmark loads every row, and sampling remains for a dataset given a row count.
- Renames are data, not code: three seeds (`product_map`, `sub_product_map`, `issue_map`) map old names to CFPB's current ones; the most specific rule wins. Raw names stay in `int_complaints_mapped` for audit (2026-12-02).
- Semantic layer format (closes open question 4): our own YAML inside dbt's `semantic_layer.yml`, not MetricFlow. Descriptions and tests are standard dbt; metrics and glossary sit in `fct_complaints`' `config.meta`. Allowed values come from `allowed_values` tests, so what the LLM is told is what the data is tested to hold. `architecture/s1_clean_tables/semantic_layer.py` is the only code that reads the file (2026-12-02).
- ~~Setups are chosen by the `SETUP` env var (`raw` / `clean` / `semantic`)~~ Superseded 2026-12-03: the three setups became architectures s0, s1 and s2. Choose one with `-a` or `ARCHITECTURE` (default `s2_semantic_layer`).
- Router (closes open question 1): the LLM decides "about the data or not" (`llm.classify`, structured JSON output, few-shot as chat turns). Out-of-scope messages get a short LLM reply and no SQL. Anything but a clear OTHER goes down the SQL path, so data questions are never lost (2026-12-02).
- The SQL checker also rejects unknown tables, table functions (`read_csv(...)`: file access) and unknown columns. Only SQLGlot's "could not be resolved" verdict rejects; other qualifier errors defer to DuckDB, so valid SQL is never blocked by a SQLGlot gap (2026-12-02).
- Ollama's context window is set to 8,192 tokens: s2's context is about 2.5k tokens, and Ollama silently cuts prompts that overflow its smaller default (2026-12-02).

Benchmark design (2026-12-03):

- **Architectures** are folders in `architecture/`: `architecture.yaml` (title, author, summary, `tables: raw | self | <architecture>`), `context.py` with `build_context(question, db)`, and optionally `dbt/` and `prompt.txt`. Each architecture with its own tables builds into its own DuckDB schema, and its SQL sees only that schema. `_template/` is the starting point for contributors.
- s0 is the **baseline**: untouched data, and only the raw table's schema in the prompt.
- **Mark's work became two architectures**, s1 (clean tables, names and keys only) and s2 (s1 + the semantic layer), so the semantic layer's own value is measured.
- **Gold SQL runs on the untouched raw table**, and its answers are **frozen per dataset**. Every architecture is scored on its result's values, never its SQL (closes open question 5).
- **Datasets**: `full` (every row) for the research numbers, run locally; `sample` (500 rows) for CI. Each loaded database records a fingerprint, the benchmark refuses answers frozen on other data, and the report never mixes datasets, models or case sets in one comparison.
- The **router is bypassed** in the benchmark, since every case is a data question; the chat UI still routes.
- **Benchmark model**: `llama3.2` (3B) by default, with temperature 0, seed 42 and an 8k context; `--model` runs another as a separate comparison. CI uses `llama3.2:1b`.
- **Every run is saved in full** (`results/runs/*.json`, committed): settings, code versions, architecture and shared-code fingerprints, the model build (digest, size, quantization) and Ollama version, the prompt template, the contexts, and per question the verdict, failure type, SQL, raw reply, tokens, timings and first rows. `results/REPORT.md` is regenerated after each run. A model tag like `llama3.2` can point to a new build after `ollama pull`, so the report compares runs only on the same build.
- **Every wrong answer gets one failure type**, from `no_sql` to `wrong_result`. Scoring is strict about values and lenient about presentation, and a percentage never matches a fraction.
- **Float noise isn't an error**: numbers within one part in a million match. The first full run showed why. SQL that computes in `FLOAT`/`REAL` (single precision) produced correct percentages that differed in the 8th digit, and 8 answers across the three architectures were scored wrong. The scorer was fixed (with `eval/test_score.py`) and the run redone; counts must still match exactly.
- **The sample's bytes are pinned** (2026-12-04): `.gitattributes` marks `data/sample.csv` `-text`, so git never converts its line endings. Its fingerprint is of its bytes, and a Windows clone (CRLF) would otherwise differ from CI's (LF) and be refused. The sample's answers were refrozen on the LF bytes git stores (`4f6f8adf77715bc8-all`): the same answers, with 13 unordered ones listing their rows in another order.
- **Runners** (closes open question 2): `eval/run.py` is the benchmark; pytest only runs smoke checks and never gates on a score; promptfoo is a viewer over saved runs.

Benchmark v2 (decided 2026-12-05 by Mrunal; the review list is [eval/REVIEW.md](eval/REVIEW.md)):

- **Keep the 100, add real users' questions, 150 at most.**
  - The first 100 stay, as the `messy_data` set. An independent review led to 13 fixes; 5 answers changed.
  - 50 new questions (q101–q150, the `real_users` set) are worded the way people ask: nicknames, relative time, judgment words, several questions in one.
  - The report shows both sets.
- **Definitions are drafted now and approved before the answers are final.** Claude drafted the meanings ([definitions/terms.yaml](definitions/terms.yaml), 18 terms) and answers that follow them and the severity draft. Mrunal and Mark approve them before s0–s3 are re-tested; until then the answers follow the drafts. *Replaced the same day: frozen as drafted for the December 8 deadline (see "The plan to December 8" below).*
- **A vague word gets one written-down meaning.**
  - A case lists the terms its gold SQL follows under `needs` (48 of the 50 new questions).
  - The report shows accuracy with and without those questions.
  - Relative time counts back from the data's last day, not from today.
- **No held-out set.** Claude wrote all 150 questions; Mrunal and Mark review them.
- **A question with several parts has gold SQL for each part** and passes only when every part is answered.
  - One result may answer several parts.
  - s0 to s5 write one SQL per question, so they will mostly fail these; the report shows how many parts each architecture answered, and a partial answer gets the outcome `missing_parts`.
- **Definitions live in the database.**
  - The pipeline loads `definitions/*.csv` into schema `definitions`, and the frozen answers record their fingerprint.
  - A changed table needs a `--force` refreeze, and the benchmark refuses to score against definitions other than the frozen ones.
  - s0 to s3 can't read the schema, because it isn't on their search path.
- **NULL and NaN both mean "no value"** when scoring. On the 500-row sample, a share of zero complaints gave NaN, and NaN never matched itself.

Judging steps, and the s0–s3 re-test (decided 2026-12-05):

- **Accuracy plus a noise check** (Mrunal). Accuracy decides which step is built on. The report also compares each step with the step it builds on, question by question: the questions won and lost, and McNemar's exact test on those two counts. A change with a 5% or higher chance of luck is "within noise" and isn't claimed as progress. The same check runs on every tweak.
  - On the first 100: s1 against s0 won 18 and lost 7, only just beyond noise (4.3%).
  - s2 against s1 won 26 and lost 5; s3 against s2 won 9 and lost 0.
  - On the 150 questions (iteration 0): s1 against s0 won 17 and lost 7, now within noise (6.4%); s2 against s1 won 27 and lost 10 (0.8%); s3 against s2 won 9 and lost 0 (0.4%).
  - Iteration 1: s4 against s3 won 6 and lost 6, within noise. 4 of those 12 flips had exactly s3's prompt: the order effect.
  - Iteration 2: s5 against s4 won 8 and lost 9, within noise.
  - Iteration 3: s6 against s5 won 22 and lost 25, within noise; real users 13 won, 3 lost; messy data 9 won, 22 lost.
  - Iteration 4: s7 against s6 won 10 and lost 8, within noise; company matching won 5 and lost none.
  - Iteration 5: s8 against s7 won 15 and lost 0, beyond noise.
  - Iteration 6: s9 against s8 won 19 and lost 9, within noise (8.7%); real users 11 won, 4 lost.
- **s2's out-of-date about paragraph stays for the re-test** (closes open question 7; Mrunal left the call to Claude). It says the database "holds a random sample of the complaints", which stopped being true when the benchmark loaded every complaint.
  - Keeping s0 to s3 unchanged means their replies to the first 100 questions should mostly repeat the 2026-12-05 runs (7 of those questions were reworded), so a difference elsewhere points to a problem.
  - After the re-test, the sentence becomes "The database holds every complaint received since December 2011.", as a tweak with its own run of s2 and s3 (`--note "about: every complaint, not a sample"`).
  - *Replaced the same day by the plan to December 8: the sentence is fixed before s2 and s3's one run on the 150 questions, and isn't measured on its own.*
- **Design docs** (Mrunal asked for them before the re-test). [docs/design.md](docs/design.md) holds the finished design, one diagram per step with what it adds in yellow, where RAG is used, the tools and the metrics. Each step's README has its own diagram, and the template asks every new step for one.

The plan to December 8 (decided 2026-12-05 by Mrunal; details in [docs/plan.md](docs/plan.md)):

- **Deliverables:** the finished architecture (s0 to s9), a deck of up to 10 slides and a report of up to 10 pages. Both are shareable Claude pages (Slides and Docs) in simple words with little text, and both follow q137 through the steps. Due December 8, 2026.
- **One run per step.** Each step runs once on the 150 questions, when it's built. No earlier step is rerun and there is no final run of all ten; this replaces "every architecture is rerun" below. Mrunal first picked a final clean run, then chose this: "one step one test on result".
- **s0 to s3 run once on the 150 questions**, after s2's sentence is fixed, so s4 compares with s3 on the same questions.
- **The benchmark is frozen as drafted.** Mark's review comments become notes for the report's limits and future work, because a change would split the results into groups that can't be compared.
- **Each step in its simplest version.** Embeddings for issue wording are future work, so no model download is needed.
- **Step decisions:**
  - s4 looks up only defined words;
  - s6's plan also lists the question's vague words, so an undefined one gets a labeled guess and goes on the review list from s6 on;
  - s7's nickname list lives in `architecture/s7_name_matching/aliases.csv`, written for the largest companies, never from benchmark questions;
  - s8 retries a suspicious result once, then adds a caveat.

Insight questions (decided 2026-12-04 by Mrunal; details in [definitions/README.md](definitions/README.md)):

- **CFPB only.** BIRD mini-dev was considered and dropped. The next goal is vague, multi-part insight questions such as "What is the most serious complaint, which companies, which safe companies?".
- **Each component is a new architecture, one change per step.** Each step builds on the best step so far and names it in `builds_on:` in its `architecture.yaml`, and the report shows the gain or loss against that step.
- **A new branch, one architecture built step by step** (2026-12-05, Mrunal). On `feature/insight-architecture` the old a0–a3 were removed and recreated as steps s0–s3 with the same content: s0_raw_schema (was a0_baseline_raw_schema), s1_clean_tables (a1_clean_star_schema), s2_semantic_layer (a2), s3_sql_repair (a3). Older entries in this file use the new names. The baseline is the raw schema, so the ladder tells the whole story. The old run files were removed, and nothing from the old branch was committed. The shared code stays: the runner, the scoring, the repair step, the fresh model start and the definitions draft.
- **The planned steps** (each is kept only if it helps; the reasons and a diagram per step are in [docs/design.md](docs/design.md#step-by-step)):
  - s4_definitions: approved meanings and defaults; an unknown word gets a labeled guess and goes to a review list;
  - s5_ready_tables: ready-made dbt tables for the hard words, so the LLM writes short SQL;
  - s6_question_plan: complete parts, in order, scope per part; code builds the answer;
  - s7_name_matching: company and product names, with aliases and fuzzy matching, only for names the plan lists;
  - s8_result_checks: no rows, ties, odd sizes;
  - s9_worked_examples: a few fixed examples in the prompt, never benchmark questions.
  - This replaces the plan of 2026-12-04 (severity in the semantic layer, split and combine, name linking, embedding linking). Embeddings wait until aliases and the 40 severity rule groups have been tried.
- **Pipeline steps are shared switches** (2026-12-04). A step's code is written once in `query/` and is off by default. An architecture turns it on under `pipeline:` in its `architecture.yaml`, so two architectures with the same switches run the same code. Adding a step changes the shared code, so every architecture is rerun. *Replaced 2026-12-05: each step runs once (see "The plan to December 8" above).*
- **The repair step** (s3, `repair: 1`): unusable SQL goes back to the LLM once, with the error, as the next turn of the same chat. Unusable means no SQL, doesn't parse, unknown table or column, a DuckDB error, or a timeout. SQL that runs but returns the wrong result is never retried, because only the gold answer could tell. The first try is the plain call, so repair can't lose a question the plain path got right, as long as each architecture starts with a freshly loaded model (see "Replies repeat only under fixed conditions").
- **"Serious" comes from a severity table** set per Issue and Sub-issue, in three tiers. Claude drafts it with a reason per row, and Mrunal and Mark approve it ([definitions/issue_severity.csv](definitions/issue_severity.csv), a draft since 2026-12-04).
  - "Information belongs to someone else" and other "isn't mine" complaints are medium: maybe identity theft, never verified.
  - The Older American and Servicemember tags are filters, not severity.
  - Monetary relief is shown alongside, never merged in.
- **Ranking companies:**
  - Companies are ranked by the share of their complaints that are high-severity: a rate, not a weighted sum, because a sum ranks by size.
  - Only companies with at least 500 complaints in the last 3 years of the snapshot count (2023-11-10 to 2026-11-09).
  - When a question names no product, the answer shows the top and bottom 3 within each of the 4 largest products in which at least 1% of complaints are high-severity (decided 2026-12-05). That leaves out credit reporting, the largest, which has 3 high-severity complaints in 13.1 million.
  - "Which companies", asked after "most serious complaint", means the highest share of high-severity complaints, so the parts are independent.
  - "Safe" is always reworded as "the lowest share of high-severity complaints", and the answer adds CFPB's caveats.
- **Question scope:**
  - In scope: ranking, describing complaint types, filtering by a named company, product, issue or state, and combinations of 2–3 of these.
  - Out of scope, with a one-line reason: "why" questions, predictions, advice, and anything that needs company size or complaint text.
- **Linking question words to data:**
  - Judgment words ("serious", "safe") resolve through the definitions file (s4), Mrunal's idea of 2026-12-05. Code, not the LLM, looks each word up, with its aliases. An unknown word gets a guess that the answer labels as one, and goes to a review list; Mrunal and Mark approve, edit or drop it, and an approval is a commit. Gold answers use approved definitions only (until the drafts are approved, they follow the drafts: see Benchmark v2).
  - Company names: fuzzy matching (DuckDB's `jaro_winkler_similarity`) plus an alias list.
  - Issue paraphrases: embeddings, later. The embedding model is a download, which needs Mrunal's OK.
  - Linking may find nothing, and "correctly found nothing" counts as right.
  - Evidence: s2's value lists cut invented names in failed SQL from 27 (s1) to 2.
- **RAG means the linking step only** (2026-12-05). For each part, RAG retrieves the real company and issue names its words refer to, and adds them to the prompt. The glossary and the semantic layer are fixed text in every prompt, not retrieved. Complaint text is out of scope.
- **The question plan (s6) is a fixed plan in code, not a tool-using agent** (Q1).
  - One LLM call turns the question into complete parts, in order, each marked in or out of scope. Shared details ("in Texas") go into every part, and a part that needs an earlier part's answer gets it from code.
  - Each part runs the same steps: look up words and names, context, SQL, check and repair, result check.
  - Code builds the answer from the result tables (changed 2026-12-05 from a combining LLM call, because small models invent numbers when they summarize). An LLM summary is optional, and code checks its numbers against the results.
  - Why not an agent: a 3B model picks the wrong tools or loops, and a fixed path can be scored step by step.
- **The RAG index lives in DuckDB** (Q3), with no vector database:
  - company names and aliases, matched with `jaro_winkler_similarity`;
  - the 442 issue texts with their vectors, matched by cosine similarity.
- **Embeddings have two switchable backends** (Q2): an Ollama embedding model, or a sentence-transformers model, which also needs PyTorch.
  - Each run records the backend it used, because different vectors give different matches.
  - Each download needs Mrunal's OK first.
- **No schema retrieval for now** (Q5, the M1 idea). The whole semantic layer is about 2,500 tokens and fits the 8k window. Revisit if the prompt outgrows it.
- ~~Langfuse for tracing (Cloud Hobby, opt-in)~~ **Dropped 2026-12-05.** Langfuse adds nothing the research needs.
  - The run files already record each question's prompt (template and context), reply, repair tries, SQL, first result rows, tokens, timings and verdict. They are kept in git (`results/` is committed) with the code fingerprints, while Langfuse traces would live in a cloud account outside git.
  - Its prompt and score features were already ruled out: prompts stay in the architecture folders, and scores stay in `eval/`.
  - Its costs were a package to download, a cloud account, questions leaving the laptop, and hooks in the shared code, which would mean rerunning every architecture.
  - Instead, from s6 on, the run files will also record each step's output (the parts, then the linked companies and issues), which the insight benchmark scores anyway. The chat app may get a local log (see the backlog).
- **The insight benchmark** will have multi-part cases, with gold for every part, for the split and for the links. Both suites run for every step.
- **Replies repeat only under fixed conditions** (2026-12-04). Temperature 0 and a fixed seed aren't enough:
  - **An Ollama update changes replies.** Ollama updates itself. Going from 0.40.20 to 0.40.21 changed 27 to 37 of each architecture's 100 replies, with the same model build and byte-identical prompts, yet each score moved by only one point. All architectures were rerun on 0.40.21. Don't update Ollama in the middle of an experiment; the report warns when compared runs differ.
  - **Ollama's prompt cache changes replies.** Ollama keeps earlier prompts in memory, across runs, and reuses the start of a new prompt when it matches. The reused part can differ in the last digits from the prompt computed whole, and near-ties then flip.
    - In the first rerun, s3 started with s2's identical prompts cached, and 5 of its 100 first replies differed from s2's. One of them, q023, went from pass to fail.
    - So `eval/run.py` now unloads and reloads the model before each architecture (`llm.fresh_start`).
    - Two cold-start runs of s2's first 23 questions matched each other reply for reply.
    - With the reload, s0 and s1 gave the same 100 replies each as the run an hour before. A run that loads afresh is therefore comparable with any other run on the same code, so only s2 and s3 need rerunning.
    - The full rerun of 2026-12-05 confirmed it. s0, s1 and s2 gave the same 100 replies as before, and s3's first try matched s2's reply on all 100 questions. s3 now loses none of s2's passes and scores 64%; it scored 63% in the first rerun, where the cache flipped q023.
  - **Replies repeat for the same cases, in the same order, on the same Ollama version and model build.** A subset (`--cases`, `--limit`) may differ slightly from a full run.

## How we design and write

From *A Philosophy of Software Design* (John Ousterhout):

- Deep modules: one small function in front, the real work hidden behind it. If callers need to know how it works, fix the interface.
- Information hiding: each design decision lives in one module. Two files that always change together mean the knowledge is in the wrong place.
- Pull complexity down: a module handles its own hard cases instead of pushing them onto callers.
- Comment first: write what a function promises before writing its code. Comments say what code can't (why, contracts, edge cases), not what the next line does.
- One name per idea, used everywhere: always "architecture", never "setup" or "variant".

## Open questions

1. ~~Router: what does it decide?~~ Decided: data question vs. out of scope (see Decisions). Still open: should it also pick the relevant tables/metrics (experiment M1)? That would now be an architecture of its own.
2. ~~pytest vs. promptfoo~~ Decided: `eval/run.py` runs the benchmark, pytest runs smoke checks, promptfoo views saved runs.
3. ~~Experiment model~~ Decided for now: Llama 3.2 (3B). Bigger models are a separate comparison (`--model`).
4. ~~Semantic layer format~~ Decided: our own YAML in dbt (see Decisions).
5. ~~Gold SQL for the raw setup~~ Decided: one gold SQL per question, on the raw table; answers frozen per dataset; scored on result values.
6. Which snapshot is the team's? The committed `full` answers are for the 2026-11-09 snapshot, while Mark profiled the 2026-12-01 export. Pick one, share that CSV, and re-freeze if it changes.
7. ~~s2's "about" paragraph says the database "holds a random sample of the complaints"~~ Decided 2026-12-05: fixed before s2 and s3's one run on the 150 questions (the plan to December 8, see Decisions).
8. Review benchmark v2 ([eval/REVIEW.md](eval/REVIEW.md)): the 13 fixes to the first 100, and the 50 new questions with their answers. Claude drafted all 150, so both of us review them (wording, gold SQL, notes) before the numbers are final. *Frozen as drafted on 2026-12-05 for the deadline: review comments become notes for the report's limits and future work.*
9. Approve the definitions (*frozen as drafted on 2026-12-05, like question 8*): the severity table ([definitions/](definitions/README.md), start with its "Review these first" list) and the 18 terms in [definitions/terms.yaml](definitions/terms.yaml).
   - ~~How q137 ranks credit reporting~~ Decided 2026-12-05 (option B in eval/REVIEW.md, section 1): when a question names no product, products with under 1% high-severity complaints are left out.
10. Which parts go through RAG (2026-12-05)? Mrunal's idea: a router decides whether a question needs RAG; if not, it goes straight to SQL. Proposed, and written into the planned design: the plan call (s6) also lists each part's company and issue words, and only those are matched (s7); a part with none skips matching. It needs no extra LLM call, and the multi-part question set can score it: a part whose gold has no names should match nothing. To confirm when s6 and s7 are built.

## After setup (research backlog)

- [x] dbt: profile the raw table, one model per cleaning rule, split into complaints / company / product / issue / location, map old category names to current ones.
- [x] Semantic layer: describe every table and column; 15 metrics as fixed SQL (e.g. timely response rate).
- [x] Context builder: read the semantic layer; three ways to show it (now architectures s0, s1, s2).
- [x] Router: out-of-scope messages get a reply, not SQL.
- [x] Benchmark: 100 questions with gold SQL on the raw table, frozen answers, categories. Version 2 (2026-12-05): 150 questions in two sets, parts and definitions (to be reviewed: open questions 8 and 9).
- [x] Eval: label every error (failure types in `eval/score.py`).
- [ ] More architectures, from `architecture/_template/`. Example: only the tables and metrics relevant to the question (M1).
- [x] s3: the repair step, as a shared pipeline switch (2026-12-04). 64%, +9 points over s2 (rerun of 2026-12-05): 9 of s2's 20 unusable queries were repaired into right answers, and none of s2's passes was lost.
- [ ] Severity table approved. Loading it next to `raw_complaints`, with its fingerprint in the frozen answers, was done 2026-12-05; approval is still pending (open question 9).
- [ ] Multi-part question set: cases with gold for every part, the plan, the matched names and the flagged guesses. Needed to measure s4 to s9. 13 cases with gold for every part were added 2026-12-05. Gold for the plan, the matched names and the flagged guesses comes with s6 and s7.
- [x] New branch `feature/insight-architecture`: a0–a3 recreated as s0–s3, docs describe the finished design first (2026-12-05).
- [x] Design page [docs/design.md](docs/design.md): the finished design, a diagram per step, where RAG is used, tools, metrics; the report's noise check against the step each one builds on (2026-12-05).
- [x] The plan to December 8, written 2026-12-05: [docs/plan.md](docs/plan.md).
- [x] Iteration 0: fix s2's sentence, then run s0 to s3 once on the 150 questions (2026-12-05, run `20261206T002331Z`). 16%, 23%, 34%, 40%; on the real-user questions 4%, 8%, 4%, 6%.
  - On the first 100, the scores fell 1 to 7 points from the earlier run. Benchmark v2 regraded 5 answers and reworded 7 questions, which explains most of it: on the 88 unchanged questions, s0 and s1 gave the same SQL (s1 differs on 1), and s2's new sentence changed 28 of s2's queries, 3 more right and 4 fewer.
- [x] Iteration 1: s4 definitions, one run on the 150 questions (2026-12-05, run `20261206T035801Z`). 40%, the same as s3; on the questions that need a definition 10% (s3: 6%). Its first try hung on a reply that never ended (q110), so every reply is now capped at 2,048 tokens.
- [x] Iteration 2: s5 ready tables, one run on the 150 questions (2026-12-06, run `20261206T135814Z`). 39%; on the questions that need a definition 10%, as s4. The ready tables match the definitions exactly; the model's SQL around them is what fails.
- [x] Iteration 3: s6 question plan, one run on the 150 questions (2026-12-06, run `20261206T153424Z`). 37%; real users 30% (s5: 10%), messy data 41% (s5: 54%). Code wrote most parts' SQL; it fails where the plan's form can't hold the question's condition.
- [x] Iteration 4: s7 name matching, one run on the 150 questions (2026-12-06, run `20261206T165647Z`). 39%; real users 38% (s6: 30%). Company names: 5 won, none lost. Issue words left out when unmatched lost 5 questions.
- [x] Iteration 5: s8 result checks, one run on the 150 questions (2026-12-06, run `20261206T185727Z`). 49%; messy data 53% (s7: 39%), real users 40%. The checks fired on 35 questions, 34 of them wrong in s7; the retry fixed 15.
- [x] Iteration 6: s9 worked examples, one run on the 150 questions (2026-12-06, run `20261206T200940Z`). 55%; real users 54% (s8: 40%), messy data 56%. q137 right for the first time. One example's guessed word spread and cost 3 questions.
- [ ] The final architecture (s9) on a bigger model, one run; which model and its download need Mrunal's OK.
- [ ] The deck (up to 10 slides) and the report (up to 10 pages), as shareable Claude pages, by December 8.
- ~~Langfuse tracing~~ Dropped 2026-12-05 (see Decisions).
- [ ] Chat log, proposed: one JSON line per chat question, kept on the laptop. Today `query/chat.py` records nothing.

## Progress

Each step's files, commands and check are in steps.md.

- [x] 0 Tools + data: `uv`, `ollama`, `node` print versions; `data/complaints.csv` exists
- [x] 1 Data → DuckDB: `raw_complaints` has 10,000 rows
- [x] 2 dbt: `dbt run` passes; `complaints` has 10,000 rows
- [x] 3 Query time: `python -m query.ask` prints SQL + answer; the chat UI answers in the browser
- [x] 4 Evals: pytest prints an accuracy; `promptfoo view` shows each question
- [ ] 5 CI: a push turns the GitHub Actions check green
- [x] 6 Data pipeline: `python -m pipeline` downloads, samples 1M rows, `dbt build` passes 66/66, semantic layer check OK
- [x] 7 Query path: router, three setups (now architectures s0–s2), SQL table/column checks, assumptions in every answer
- [x] 8 Benchmark: architectures s0–s2, 100 cases frozen on `full` and `sample`, `eval/run.py` writes `results/runs/` and `results/REPORT.md` for a full run

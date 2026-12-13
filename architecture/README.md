# Architectures

The project builds one architecture, one component at a time. Each folder here is one **step** of it: a complete way of answering plain-English questions about the messy CFPB data, which adds one component to the step before it. The benchmark ([eval/](../eval/README.md)) scores every step on the same questions, on the same frozen data, with the same LLM, so each component's gain or loss is measured. The finished design, a diagram of every step with what it adds, where RAG is used, the tools and the metrics: [docs/design.md](../docs/design.md). Each step's README has its own diagram.

| Step | Author | Tables the LLM queries | What it adds |
|---|---|---|---|
| [s0_raw_schema](s0_raw_schema/) | Mrunal Shah | `raw_complaints`, untouched | The baseline: `CREATE TABLE` with the raw column names and types, nothing else |
| [s1_clean_tables](s1_clean_tables/) | Mark Wagh | its own: cleaned star schema (dbt) | Clean tables: `CREATE TABLE`s with names, types and keys |
| [s2_semantic_layer](s2_semantic_layer/) | Mark Wagh | s1's tables | The semantic layer: descriptions, allowed values, metrics and a glossary |
| [s3_sql_repair](s3_sql_repair/) | Mrunal Shah | s1's tables | Repair: unusable SQL goes back to the LLM once with the error (pipeline: `repair: 1`) |
| [s4_definitions](s4_definitions/) | Mrunal Shah | s1's tables, plus the `definitions` schema | Definitions: the approved meaning of each vague word the question uses, found by code (`definitions: true`) |
| [s5_ready_tables](s5_ready_tables/) | Mrunal Shah | its own: views of s1's tables, plus ready tables | Ready tables: each complaint's severity and time-word columns, company severity rankings and serious issues, built by dbt; the definitions' SQL points to them |
| [s6_question_plan](s6_question_plan/) | Mrunal Shah | s5's tables | The question plan: the LLM splits the question into parts and fills in a form for each; code writes each part's SQL on s5's tables and builds the answer (pipeline: `plan: true`) |
| [s7_name_matching](s7_name_matching/) | Mrunal Shah | s5's tables | Name matching, the RAG step: company names the plan gives matched by short names, legal endings, first words and typos; issue words by the words they share; each match named in the answer |
| [s8_result_checks](s8_result_checks/) | Mrunal Shah | s5's tables | Result checks: no rows, the wrong number of rows, a tie at the cut-off, a condition code's SQL left out; the model retries once, then a caveat (pipeline: `checks: true`) |
| [s9_worked_examples](s9_worked_examples/) | Mrunal Shah | s5's tables | Worked examples: 8 made-up questions with their plans in the plan prompt, covering every field of the form; never benchmark questions |
| [s10_answer_check](s10_answer_check/) | Mark Wagh | s5's tables | Answer check: the model checks each part's SQL and result against the question once; a "no" with a reason gets one retry, else a caveat (pipeline: `verify: true`) |
| [s11_complaint_rag](s11_complaint_rag/) | Mark Wagh | s5's tables, plus a Qdrant index | RAG: every complaint in profiles SQL computed (per company, company and product, product, issue, state), embedded in Qdrant; each part answered from the exact and nearest profiles, numbers checked by code (pipeline: `rag: always`) |
| [s12_rag_router](s12_rag_router/) | Mark Wagh | s5's tables, plus s11's index | Router: one LLM call sends each part to SQL (s10's path), to RAG (s11's profiles) or leaves it out of scope (pipeline: `rag: routed`) |

Results: [results/REPORT.md](../results/REPORT.md).

**Each step changes one thing,** and names the step it changes in `builds_on:`. The report shows each step's accuracy against that one, so the leaderboard reads as a ladder: what each added component gained or lost. It also lists the questions each step won and lost against that one, and marks a change that luck could explain as "within noise" ([docs/design.md](../docs/design.md#judging-a-step)). A new step builds on the best step so far; a step that lowers accuracy stays in the report but isn't built on. In the code, a step is an "architecture" (`architecture.load(name)`), the word the rest of this page uses.

## What an architecture may change, and what it may not

```mermaid
flowchart LR
    subgraph ARCH ["Yours: architecture/&lt;name&gt;/"]
        DBT["dbt/ (optional)<br/>your tables, in your schema"]
        CTX["context.py<br/>what the LLM is told"]
        PR["prompt.txt (optional)<br/>the instructions"]
        PL["pipeline: (optional)<br/>shared steps switched on"]
    end
    subgraph FIXED ["Shared and fixed: same for everyone"]
        RAW[("raw_complaints<br/>frozen dataset")]
        LLM["LLM + options<br/>(temperature 0, seed, 8k context)"]
        SQL["SQL extraction · checks · execution"]
        SC["frozen answers · scoring"]
    end
    RAW --> DBT
    CTX --> LLM
    PR --> LLM
    PL --> SQL
    LLM --> SQL --> SC
```

| You may change | You may not change (shared code, used by every architecture) |
|---|---|
| your own dbt models, seeds and tests, built into your own schema | the dataset, `raw_complaints`, and the frozen answers |
| the context: anything you compute from your tables or files in your folder | the model and its options (`query/llm.py`) |
| the prompt around the context (`prompt.txt`) | how SQL is pulled from the reply, checked and run (`query/`) |
| which shared pipeline steps run (`pipeline:` in `architecture.yaml`) | the code of each pipeline step (`query/`) |
| whether your SQL may also read the decided definitions (`definitions: true`) | the definitions themselves (`definitions/`, decided by people) |
| the assumptions shown to chat users (not scored) | the cases and the scoring rule (`eval/`) |

**Pipeline steps** are query-time steps around the plain path (one prompt, one reply, one SQL). Their code is shared, and every step is off unless an architecture switches it on:

| Switch | What it does | Default |
|---|---|---|
| `repair: N` (0–3) | When the SQL can't be used (no SQL, doesn't parse, unknown table or column, DuckDB error, timeout), the LLM sees the error as the next turn of the same chat and writes the SQL again, up to N times. SQL that runs but returns the wrong result is never retried. | 0 |
| `checks: true` | With the plan on: the architecture's `check_part()` checks each part's result. A suspicious one goes to the model once more, with the warning at the end of its context; the retry is kept if it passes, else the first result stays, with a caveat. A tie only gets a caveat. | false |
| `plan: true` | One LLM call splits the question into standalone parts (JSON output), each in or out of scope. The architecture's `plan_parts()` makes the plan and `part_sql()` writes a part's SQL; a part it can't write goes the plain path, with repair. Each part's result is part of the answer, and the benchmark matches each one. | false |
| `verify: true` | With the plan on: once a part's result is final, the model is asked once whether its SQL and result answer the whole question. A "no" with a reason sends the part back to the model once; the retry is kept only if it runs and passes the checks, else a caveat. | false |
| `rag: always` or `routed` | With the plan on: parts answered from the complaint profiles in a Qdrant index (`query/rag.py`) instead of by SQL. The architecture's `documents(db)` writes the profiles; `python -m pipeline` embeds them (Ollama, `nomic-embed-text`). `always`: every part; `routed`: the part router (`query/part_router.py`) picks SQL, RAG or out of scope for each part. | off |

If your idea needs a new step, or any other change to shared code, it is a change for **every** architecture. Write the step in `query/`, off by default, and add its switch to `architecture.Pipeline`. Propose it in its own pull request, and rerun every architecture afterwards: the shared-code fingerprint changes, and the report warns about comparing runs across it.

## Make a new architecture

1. **Copy the template** and pick a name: the next free number, then what it does, in `snake_case`. The name must be a valid Python identifier, and it is also your DuckDB schema. Folders whose names start with `_`, like `_template`, are never treated as architectures.
   ```bash
   cp -r architecture/_template architecture/s4_my_idea
   ```
2. **Fill in `architecture.yaml`**: title, author, a summary of the idea, and `tables`:
   - `tables: raw`: query `raw_complaints` as loaded; delete `dbt.example/`.
   - `tables: self`: rename `dbt.example/` to `dbt/` and write your models; they build into schema `s4_my_idea`.
   - `tables: s1_clean_tables`: reuse another architecture's built tables (it must have `tables: self`).

   Optionally, add `builds_on: <architecture>` (the one your single change is made to), `pipeline:` (the shared steps to switch on, e.g. `repair: 1`) and `definitions: true` (your SQL may also read the `definitions` schema, such as the severity table).
3. **Write `context.py`**: `build_context(question, db)` returns the text the LLM sees. Optional hooks are listed below.
4. **Optionally** rename `prompt.txt.example` to `prompt.txt` to replace the shared prompt.
5. **Write your `README.md`** from the template: the idea, a diagram with your component in yellow (start from the step you build on in [docs/design.md](../docs/design.md#step-by-step)), the hypothesis, what differs from the architecture you build on.
6. **Build, check, run:**
   ```bash
   uv run python -m pipeline --architecture s4_my_idea --dataset sample   # build + checks, fast
   uv run python -m architecture.s4_my_idea.context --dataset sample      # print your context (if you kept the __main__ block)
   uv run python eval/run.py -a s4_my_idea --dataset sample --limit 10    # quick try
   uv run python -m pipeline --architecture s4_my_idea                    # full data
   uv run python eval/run.py -a s4_my_idea --note "first version"         # the real run; commit results/
   ```

## The interface

`context.py` is a module with one required function and a few optional ones:

```python
def build_context(question: str, db) -> str:
    """Required. The text inserted into the prompt as {context}."""

def validate(db) -> list[str]:
    """Optional. Problems found after your tables are built (empty = OK); the pipeline stops on any."""

def assumptions(sql: str) -> list[str]:
    """Optional. Notes shown to chat users about what an answer means. Never scored."""

def documents(db):
    """Needed with pipeline: rag. Yields {"id", "text", "payload"}: the documents the RAG
    index holds (s11: complaint profiles). payload keys kind, company, product, issue and
    state are used by retrieval."""
```

`db` is a `query.executor.Database` that sees only your schema (or `main` for `tables: raw`), plus the `definitions` schema with `definitions: true`:

| Call | Returns |
|---|---|
| `db.describe("fct_complaints")` | `[(column, type), ...]` |
| `db.tables()` | `{table: {column: type}}` for every table you can see |
| `db.run(sql)` | `(columns, rows)`, read-only |

`prompt.txt` must contain `{context}`, `{question}` and `{reply_format}` (the shared instruction to answer in a ```` ```sql ```` block, which the SQL compiler parses). Write any other literal brace as `{{` or `}}`.

## Rules that keep the comparison fair

- **Never read the benchmark.** No code or file in your architecture may read `eval/` (cases, gold SQL, answers) or tune itself to specific benchmark questions. Describe the data and the domain; the benchmark measures how well that generalizes. The approved business definitions in `definitions/` are not the benchmark: they are what every user of the system would be told, and from s4 on an architecture may use them.
- **Never edit `raw_complaints`.** Clean data in your own dbt models.
- **Stay inside your folder.** Your fingerprint covers every file in it; that is how each run records exactly which version produced it. You may import another architecture's code (s2 imports s1's), but then set `tables:` to that architecture, or mention it in your README, so the dependency is visible.
- **Same data, same model.** Compare runs only within one report group: the same dataset, model build and cases. The report does this for you, and it warns when compared runs used different shared code or Ollama versions. Each architecture starts with the model freshly loaded, so the architecture that ran before it can't change its replies through Ollama's prompt cache ([eval/README.md](../eval/README.md#running)).
- **Record every tweak.** Run with `--note "what changed"`, and commit the run file under `results/runs/` together with the change. The report's history then shows what each tweak did.

## How it runs

```mermaid
sequenceDiagram
    participant R as eval/run.py
    participant P as pipeline.build
    participant A as your architecture
    participant Q as ask() (shared)
    participant S as eval/score.py
    R->>P: ensure_built (dbt build into your schema if dbt/ changed)
    loop each of the 150 cases
        R->>Q: ask(question, your architecture, router skipped)
        Q->>A: build_context(question, db)
        A-->>Q: context
        Q->>Q: prompt -> LLM -> SQL -> check -> run (your schema only), plus your switched-on steps (e.g. repair)
        Q-->>R: answer + trace (SQL, reply, tokens, timings)
        R->>S: compare with the frozen answer
    end
    R->>R: results/runs/<run>__<you>.json, then REPORT.md
```

The pipeline builds your dbt project with the shared [profiles.yml](profiles.yml), which points dbt at the dataset's DuckDB file and your schema. Don't add your own `profiles.yml`.

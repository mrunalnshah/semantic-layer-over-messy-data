# System architecture

How the code is built today: the stages, one question end to end, each module's contract, how failures surface, and how the data sits in DuckDB. What the system is meant to become, with a diagram of every step, where RAG is used, the tools and the metrics: [design.md](design.md).

## How the code is built

There are three stages. Everything at query time sits behind `ask(question, architecture) → Answer`, and an architecture plugs in at two points: the tables it builds and the context it writes.

### System

```mermaid
flowchart TB
    subgraph S1 ["1 · Data pipeline: pipeline/"]
        direction LR
        DL["download.py"] --> CSV[("complaints.csv<br/>or sample.csv")] --> LOAD["load.py<br/>every row, as text"] --> RAW[("main.raw_complaints<br/>+ raw_load_info")]
        DEFS["definitions.py<br/>definitions/*.csv"] --> DSC[("schema definitions<br/>+ its fingerprint")]
        RAW --> BUILD["build.py<br/>dbt build per architecture"] --> SCH[("one schema per architecture<br/>e.g. s1_clean_tables.*")]
    end
    subgraph S2 ["2 · Query time: ask(question, architecture) → Answer"]
        direction LR
        R["router"] --> CB["architecture's<br/>context.py"] --> LLM["llm"] --> SC["sql<br/>compiler"] --> CK["sql<br/>checker"] --> EX["executor"] --> AC["answer<br/>composer"]
        R -->|"out of scope"| DEC["llm.decline"] --> AC
    end
    subgraph S3 ["Callers: they only see ask()"]
        direction LR
        UI["chat.py<br/>Chainlit"] ~~~ RUN["eval/run.py<br/>benchmark"] ~~~ PT["pytest<br/>smoke checks"]
    end
    S1 -->|"one DuckDB file per dataset"| S2
    S3 -->|"ask()"| S2
```

### One question, end to end

```mermaid
sequenceDiagram
    autonumber
    actor U as Caller (UI or benchmark)
    participant A as ask()
    participant R as router
    participant C as architecture context.py
    participant L as llm (Ollama)
    participant S as sql_compiler
    participant K as sql_checker
    participant E as executor (DuckDB)
    participant M as answer_composer
    U->>A: question, architecture, dataset
    A->>R: route(question) (skipped by the benchmark)
    R->>L: classify(question)
    L-->>R: DATA (OTHER → llm.decline → Answer, stop)
    R-->>A: "sql"
    A->>C: build_context(question, db), where db sees only the architecture's schema
    C->>E: DESCRIBE its tables (and anything else it needs)
    E-->>C: columns
    C-->>A: context text
    A->>L: generate(question, context, architecture's prompt)
    L-->>A: reply with SQL in a code block, tokens, seconds
    A->>S: compile_sql(reply)
    S-->>A: SQL
    A->>K: check_sql(SQL, db)
    K-->>A: SQL, one read query on known tables and columns
    A->>E: run(SQL), read-only, time limit
    E-->>A: columns, rows
    opt repair step switched on, and the SQL was unusable (no SQL, parse, unknown table or column, DuckDB error, timeout)
        A->>L: repair(reply, error): the next turn of the same chat
        L-->>A: new reply, compiled, checked and run again (up to the architecture's repair: N)
    end
    A->>M: compose(question, SQL, columns, rows, db)
    M-->>A: Answer (+ trace: prompt, reply, tokens, timings, failed tries)
    A-->>U: Answer
```

### Module contracts

| Box | File | Interface | Today |
|---|---|---|---|
| Download | `pipeline/download.py` | `download(refresh) → csv path` | resumable, retries with backoff, snapshot-pinned |
| Datasets | `pipeline/datasets.py` | `get(name) → Dataset` | `full` = every row of `complaints.csv`; `sample` = `sample.csv`; one DuckDB file each |
| Load | `pipeline/load.py` | `load(dataset, force) → rows` | CSV → `raw_complaints` (every column as text) + `raw_load_info` with the dataset fingerprint; skipped when the CSV is unchanged |
| Definitions | `pipeline/definitions.py` | `load(dataset, force)`, `fingerprint()`, `loaded_fingerprint(dataset)` | `definitions/*.csv` → schema `definitions` (one text table per file) + `_load_info` with their fingerprint; the gold SQL reads it, s0 to s3 can't; skipped when unchanged |
| Build | `pipeline/build.py` | `ensure_built(architecture, dataset)` | `dbt build` into the architecture's schema, only when its dbt project or the data changed |
| Architectures | `architecture/__init__.py` | `load(name) → Architecture`, `names()`, `current()` | checks `architecture.yaml` (incl. `pipeline:` switches and `builds_on:`), `context.py`, optional `prompt.txt` and `dbt/`; `.database(dataset)`, `.fingerprint()`, `.pipeline` |
| Context | `architecture/<name>/context.py` | `build_context(question, db) → str`; optional `validate(db)`, `assumptions(sql)` | s0: raw `CREATE TABLE`; s1: clean tables with keys; s2 and s3: plus the semantic layer |
| dbt (s1) | `architecture/s1_clean_tables/dbt/` | `raw_complaints` → `fct_complaints` + 4 dims | 13 cleaning rules, 3 rename seeds, 55 data tests |
| Semantic layer (s1, s2) | `architecture/s1_clean_tables/semantic_layer.py` | `load() → SemanticLayer`, `validate(layer, db)` | reads `semantic_layer.yml`: descriptions, values, keys, 15 metrics, glossary |
| Router | `query/router.py` | `route(question) → "sql" \| "out_of_scope"` | LLM classifies (JSON output, few-shot chat turns); bypassed by the benchmark |
| LLM | `query/llm.py` | `generate(question, context, template, model) → Reply`; `repair(reply, error) → Reply`; `classify`, `decline`; `fresh_start(model)` | Llama 3.2 on Ollama; temperature 0, seed 42, 8k context; reports tokens and seconds; the benchmark reloads the model before each architecture, so Ollama's prompt cache starts empty |
| SQL Compiler | `query/sql_compiler.py` | `compile_sql(reply) → str` | pulls the SQL out of the reply's code block; owns `REPLY_FORMAT` |
| SQL Checker | `query/sql_checker.py` | `check_sql(sql, db) → str`, raises `SQLRejected(kind)` | one read query; tables in the architecture's schema only; known columns |
| Executor | `query/executor.py` | `Database(path, schemas).run(sql, max_rows, timeout_s)`, `.tables()`, `.describe(table)` | fresh read-only connection per query, search path set to the architecture's schema, `QueryTimeout` |
| Answer Composer | `query/answer_composer.py` | `compose(...)`, `out_of_scope(reply) → Answer` | value or size, plus data, date and architecture assumptions |
| Ask | `query/ask.py` | `ask(question, architecture, dataset, *, model, use_router, max_rows, timeout_s) → Answer` | the one entry point; runs the architecture's switched-on pipeline steps (today: repair) |
| Chainlit | `query/chat.py` | message → rendered `Answer` | answer, SQL, first 20 rows, assumptions; `ARCHITECTURE`, `CFPB_DATASET` |
| Benchmark | `eval/run.py`, `eval/report.py` | CLI | see [eval/README.md](../eval/README.md) |

`Answer` = `text, sql, columns, rows, assumptions, error, error_type, route, architecture, truncated, trace`

### When something fails

```mermaid
flowchart LR
    ASK["ask(question)"] --> W{"What failed?"}
    W -->|"nothing"| OK["Answer"]
    W -->|"not a data question"| OOS["Answer with route = out_of_scope<br/>LLM's reply, no SQL"]
    W -->|"the SQL"| BAD["Answer with error and error_type set<br/>no_sql · parse_error · not_one_statement · not_read_query ·<br/>table_function · unknown_table · unknown_column ·<br/>execution_error · timeout<br/>→ the benchmark records the type"]
    W -->|"the system"| DOWN["raises<br/>Ollama down · no database<br/>→ the run stops, CI goes red"]
```

### Data in DuckDB

```mermaid
flowchart LR
    CSV[("CSV<br/>text columns")] --> RAW[("main.raw_complaints<br/>untouched; s0 and the gold SQL read it")]
    DCSV[("definitions/*.csv<br/>approved by people")] --> DEF[("definitions.issue_severity<br/>the gold SQL reads it; s4 on will")]
    RAW --> STG["stg_complaints<br/>R1–R10"]
    STG --> INT["int_complaints_mapped<br/>rename seeds"]
    INT --> MODEL[("s1_clean_tables.fct_complaints<br/>+ company, product, issue, location<br/>s1 and s2 read these")]
    YML["semantic_layer.yml<br/>descriptions + 15 metrics"] --> CB["s1 context (names and keys)<br/>s2 context (everything)"]
```

The s1 star schema:

```mermaid
erDiagram
    FCT_COMPLAINTS }o--|| DIM_COMPANY : "company_id"
    FCT_COMPLAINTS }o--|| DIM_PRODUCT : "product_id"
    FCT_COMPLAINTS }o--o| DIM_ISSUE : "issue_id"
    FCT_COMPLAINTS }o--o| DIM_LOCATION : "state_code"
```

Every cleaning rule and judgment call in s1: [data.md](data.md).

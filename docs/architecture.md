# Architecture

Three stages. Each box in the proposal's diagram is one file with one function, and everything at query time sits behind `ask(question) → Answer`.

## System

```mermaid
flowchart TB
    subgraph S1 ["1 · Data pipeline — pipeline/"]
        direction LR
        DL["download.py"] --> CSV[("complaints.csv")] --> LOAD["load.py<br/>1M random rows"] --> RAW[("raw_complaints")] --> DBT["dbt build<br/>staging → mapped → marts"] --> CLEAN[("fct_complaints<br/>+ 4 dims")]
        SL["semantic_layer.yml"] -.- DBT
    end
    subgraph S2 ["2 · Query time — ask(question) → Answer"]
        direction LR
        R["router"] --> CB["context<br/>builder"] --> LLM["llm"] --> SC["sql<br/>compiler"] --> CK["sql<br/>checker"] --> EX["executor"] --> AC["answer<br/>composer"]
        R -->|"out of scope"| DEC["llm.decline"] --> AC
    end
    subgraph S3 ["Callers — they only see ask()"]
        direction LR
        UI["chat.py<br/>Chainlit"] ~~~ PT["pytest"] ~~~ PF["promptfoo"]
    end
    S1 -->|"one DuckDB file"| S2
    S3 -->|"ask()"| S2
```

## One question, end to end

```mermaid
sequenceDiagram
    autonumber
    actor U as Caller (UI or eval)
    participant A as ask()
    participant R as router
    participant C as context_builder
    participant L as llm (Ollama)
    participant S as sql_compiler
    participant K as sql_checker
    participant E as executor (DuckDB)
    participant M as answer_composer
    U->>A: question
    A->>R: route(question)
    R->>L: classify(question)
    L-->>R: DATA (OTHER → llm.decline → Answer, stop)
    R-->>A: "sql"
    A->>C: build_context(question, route)
    C->>E: DESCRIBE each table of the setup
    E-->>C: columns
    C-->>A: CREATE TABLEs (+ semantic layer if SETUP=semantic)
    A->>L: generate(question, context)
    L-->>A: reply with SQL in a code block
    A->>S: compile_sql(reply)
    S-->>A: SQL
    A->>K: check_sql(SQL)
    K-->>A: SQL, one read query
    A->>E: run(SQL), read-only
    E-->>A: columns, rows
    A->>M: compose(question, SQL, columns, rows)
    M-->>A: Answer
    A-->>U: Answer
```

## Module contracts

| Box | File | Interface | Today |
|---|---|---|---|
| Download | `pipeline/download.py` | `download(refresh) → csv path` | resumable, retries with backoff, snapshot-pinned, writes `snapshot.json` |
| Python | `pipeline/load.py` | CSV → `raw_complaints` + `raw_load_info` | deterministic random sample (default 1M), every column as text |
| dbt | `pipeline/dbt/` | `raw_complaints` → `fct_complaints` + 4 dims | 13 cleaning rules, 3 rename seeds, 55 data tests |
| Semantic layer | `pipeline/semantic_layer.py` | `load() → SemanticLayer`, `validate()` | reads `semantic_layer.yml`: descriptions, values, keys, 15 metrics, glossary |
| Router | `query/router.py` | `route(question) → "sql" \| "out_of_scope"` | LLM classifies (JSON output, few-shot chat turns) |
| Context Builder | `query/context_builder.py` | `build_context(question, route) → str` | `SETUP` = raw / clean / semantic |
| LLM | `query/llm.py` | `generate`, `classify`, `decline` | Llama 3.2 on Ollama, temperature 0, 8k context |
| SQL Compiler | `query/sql_compiler.py` | `compile_sql(reply) → str` | pulls the SQL out of the reply's code block |
| SQLGlot | `query/sql_checker.py` | `check_sql(sql) → str` | one read query; real tables only; known columns |
| DuckDB | `query/executor.py` | `run(sql, max_rows=None) → (columns, rows)` | fresh read-only connection per query |
| Answer Composer | `query/answer_composer.py` | `compose(...)`, `out_of_scope(reply) → Answer` | value or size, plus sample/date/renaming assumptions |
| Chainlit | `query/chat.py` | message → rendered `Answer` | answer, SQL, first 20 rows, assumptions |

`Answer` = `text, sql, columns, rows, assumptions, error, route`

## When something fails

```mermaid
flowchart LR
    ASK["ask(question)"] --> W{"What failed?"}
    W -->|"nothing"| OK["Answer"]
    W -->|"not a data question"| OOS["Answer with route = out_of_scope<br/>LLM's reply, no SQL"]
    W -->|"the SQL"| BAD["Answer with error set<br/>won't parse · not a read query · unknown table/column · DuckDB rejects it<br/>→ evals count it wrong"]
    W -->|"the system"| DOWN["raises<br/>Ollama down · no database<br/>→ pytest and CI go red"]
```

## Data

```mermaid
flowchart LR
    CSV[("complaints.csv<br/>text columns")] --> RAW[("raw_complaints<br/>1M-row random sample")]
    RAW --> STG["stg_complaints<br/>R1–R10"]
    STG --> INT["int_complaints_mapped<br/>rename seeds"]
    INT --> MODEL[("fct_complaints + company,<br/>product, issue, location")]
    YML["semantic_layer.yml<br/>descriptions + 15 metrics"] --> CB["context builder"]
```

```mermaid
erDiagram
    FCT_COMPLAINTS }o--|| DIM_COMPANY : "company_id"
    FCT_COMPLAINTS }o--|| DIM_PRODUCT : "product_id"
    FCT_COMPLAINTS }o--o| DIM_ISSUE : "issue_id"
    FCT_COMPLAINTS }o--o| DIM_LOCATION : "state_code"
```

Every cleaning rule and judgment call: [data.md](data.md).

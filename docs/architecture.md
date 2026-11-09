# Architecture

Three stages. Each box in the proposal's diagram is one file with one function, and everything at query time sits behind `ask(question) → Answer`.

## System

```mermaid
flowchart TB
    subgraph S1 ["1 · Data pipeline — pipeline/"]
        direction LR
        CSV[("complaints.csv")] --> LOAD["load.py"] --> RAW[("raw_complaints")] --> DBT["dbt models"] --> CLEAN[("complaints")]
        SL["semantic_layer.yml"] -.- DBT
    end
    subgraph S2 ["2 · Query time — ask(question) → Answer"]
        direction LR
        R["router"] --> CB["context<br/>builder"] --> LLM["llm"] --> SC["sql<br/>compiler"] --> CK["sql<br/>checker"] --> EX["executor"] --> AC["answer<br/>composer"]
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
    R-->>A: "sql"
    A->>C: build_context(question, route)
    C->>E: DESCRIBE complaints
    E-->>C: columns
    C-->>A: CREATE TABLE complaints (...)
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

| Box | File | Interface | Placeholder today |
|---|---|---|---|
| Python | `pipeline/load.py` | CSV → table `raw_complaints` | first N rows, every column as text |
| dbt | `pipeline/dbt/` | `raw_complaints` → `complaints` | `select *`; `semantic_layer.yml` has one description |
| Router | `query/router.py` | `route(question) → str` | always `"sql"` |
| Context Builder | `query/context_builder.py` | `build_context(question, route) → str` | columns of `complaints` as `CREATE TABLE` |
| LLM | `query/llm.py` | `generate(question, context) → str` | Llama 3.2 on Ollama, fixed prompt, temperature 0 |
| SQL Compiler | `query/sql_compiler.py` | `compile_sql(reply) → str` | pulls the SQL out of the reply's code block |
| SQLGlot | `query/sql_checker.py` | `check_sql(sql) → str` | must parse as one read-only query |
| DuckDB | `query/executor.py` | `run(sql) → (columns, rows)` | fresh read-only connection per query |
| Answer Composer | `query/answer_composer.py` | `compose(question, sql, columns, rows) → Answer` | one cell → its value, else a row count |
| Chainlit | `query/chat.py` | message → rendered `Answer` | answer, SQL, first 20 rows, assumptions |

`Answer` = `text, sql, columns, rows, assumptions, error`

## When something fails

```mermaid
flowchart LR
    ASK["ask(question)"] --> W{"What failed?"}
    W -->|"nothing"| OK["Answer"]
    W -->|"the SQL"| BAD["Answer with error set<br/>won't parse · not a read query · DuckDB rejects it<br/>→ evals count it wrong"]
    W -->|"the system"| DOWN["raises<br/>Ollama down · no database<br/>→ pytest and CI go red"]
```

## Data

```mermaid
flowchart LR
    classDef planned stroke-dasharray: 5 5
    CSV[("complaints.csv<br/>text columns")] --> RAW[("raw_complaints<br/>exact copy")]
    RAW --> NOW[("complaints<br/>today: select *")]
    RAW -.-> RULES["cleaning models<br/>one per rule"]:::planned
    RULES -.-> MODEL[("complaints + company,<br/>product, issue, location")]:::planned
    YML["semantic_layer.yml<br/>descriptions + ~12 metrics"]:::planned -.-> CB["context builder"]
```

Planned model, from the proposal:

```mermaid
erDiagram
    COMPLAINT }o--|| COMPANY : "against"
    COMPLAINT }o--|| PRODUCT : "about"
    COMPLAINT }o--|| ISSUE : "raises"
    COMPLAINT }o--|| LOCATION : "filed from"
```

Dashed = planned; the work is in the [backlog](../context.md#after-setup-research-backlog).

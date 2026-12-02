# Evaluation

Same questions, same model, same prompt; only the context changes. The score is execution accuracy.

## Experiment

```mermaid
flowchart LR
    QS["questions.yaml<br/>written before the semantic layer"]
    subgraph SETUPS ["Setups: only the context differs"]
        RAWS["raw schema"]
        CLEAN["clean tables"]
        SEM["clean tables +<br/>semantic layer"]
    end
    SYS["same model · same prompt<br/>temperature 0"]
    OUT["accuracy per setup<br/>+ a label for every error"]
    QS --> RAWS & CLEAN & SEM
    RAWS & CLEAN & SEM --> SYS
    SYS --> OUT
```

The setup switch exists: `SETUP=raw|clean|semantic` (default `semantic`), read only by `query/context_builder.py`. The benchmark's gold SQL currently targets the clean schema; per-setup gold SQL for `raw` is part of the evaluation work.

## Scoring one question

```mermaid
flowchart LR
    Q["question"] --> ASK["ask()"] --> SQL["system's SQL"] --> R1["run"]
    G["gold SQL"] --> R2["run"]
    R1 --> CMP{"same rows,<br/>any order?"}
    R2 --> CMP
    CMP -->|"yes"| PASS["PASS"]
    CMP -->|"no, or the SQL fails"| FAIL["FAIL"]
```

Defined once, in `eval/score.py`. Column names and row order don't count; values do.

## One benchmark, two runners

```mermaid
flowchart LR
    Y["questions.yaml"]
    PT["pytest<br/>test_benchmark.py"]
    PF["promptfoo<br/>run_promptfoo.py"]
    S["score.py"]
    GATE["accuracy ≥ MIN_ACCURACY<br/>the CI gate, 0 for now"]
    VIEW["one row per question<br/>promptfoo view"]
    Y --> PT & PF
    PT & PF --> S
    PT --> GATE
    PF --> VIEW
```

## CI on every push

```mermaid
flowchart LR
    PUSH["git push"] --> ENV["uv sync (locked)<br/>Ollama + llama3.2:1b"] --> DATA["sample.csv → DuckDB → dbt"] --> PT["pytest"] --> PF["promptfoo"] --> RES["green unless<br/>the system is broken"]
```

A low score never fails CI; a broken system always does.

## Add a question

```yaml
- description: complaints from Texas
  vars:
    question: How many complaints came from Texas?
    gold_sql: SELECT count(*) FROM complaints WHERE "State" = 'TX'
```

Append it to `eval/questions.yaml`; both runners pick it up.

# s3: Semantic layer + SQL repair

*Author: Mrunal Shah · Builds on: [s2](../s2_semantic_layer/) · Tables: `s1_clean_tables` (it builds none of its own) · Shared prompt · Pipeline: `repair: 1`*

## Idea

s2's context and tables, unchanged, plus one shared pipeline step: the **repair step**. When the LLM's SQL can't be used, the error goes back to the LLM as the next turn of the same chat, and it writes the SQL once more. "Can't be used" means the reply has no SQL, the SQL doesn't parse, names a table or column that doesn't exist, fails in DuckDB, or times out. A result that runs but is wrong is never retried, because only the gold answer could tell, and the system doesn't have it.

The repair code is shared ([query/ask.py](../../query/ask.py), [query/llm.py](../../query/llm.py)). Any architecture can turn it on with `pipeline: {repair: N}` in its `architecture.yaml`, and s3 is the first that does. So s3 minus s2 is the value of one repair try alone.

## How it answers

What s3 adds to [s2](../s2_semantic_layer/) is in yellow. Every step's diagram, and the finished design: [docs/design.md](../../docs/design.md#step-by-step).

```mermaid
flowchart LR
    Q(["question"]) --> CTX["context · s2"] --> LLM["LLM writes SQL"] --> CHK["check SQL"] --> RUN["run SQL"] --> A(["answer"])
    CHK -->|"no SQL, won't parse,<br/>unknown table or column"| FIX["repair: the error goes back<br/>as the next turn of the chat, once"]:::added
    RUN -->|"DuckDB error, timeout"| FIX
    FIX --> LLM
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
```

## Results

On all 150 questions (full data, llama3.2, run `20261206T002331Z`): **40%** (60 of 150), +6 points over s2, with 91% of its SQL running. That is 57% on the first 100 questions and 6% on the 50 real-user questions.
- 43 questions went to repair, 29 of them ran afterwards, and 9 came back right.
- It won those 9 against s2 and lost none, so the gain is beyond noise (a 0.4% chance of luck).
- As predicted below, it lost none of s2's right answers, and the gain stayed well under the ceiling (43 questions).
- The real-user questions are where it fails: 3 of 50 right. 48 of them need a written-down definition ("last year", "serious", "the safest"), which s0 to s3 can't read. That is what [s4](../s4_definitions/) adds.

Every number, question by question: [results/REPORT.md](../../results/REPORT.md).

## Hypothesis

Execution-guided self-correction is the one pipeline step that recent text-to-SQL studies found helps consistently (see the decisions in [context.md](../../context.md)). In s2's first full run, **20 of its 46 failures were SQL that never ran**:

| Failure | Cases | Example (s2's error) |
|---|--:|---|
| `unknown_column` | 11 | `sub_issue` read from `fct_complaints` instead of joining `dim_issue` |
| `execution_error` | 7 | `product` compared with `'Debt collection'`, although it is a key (`product_id`) |
| `unknown_table` | 1 | `metrics` queried as a table |
| `parse_error` | 1 | a broken string literal |

Those are the only questions s3 can change.
- **It can't lose a question s2 got right.** The first try is s2's own call: the same prompt, temperature 0 and seed, and a freshly loaded model, so the reply is s2's. (The runner reloads the model before each architecture: without that, Ollama's prompt cache changed 5 of s3's first replies in an earlier run; see [eval/README.md](../../eval/README.md#running).) The repair step only runs when that try failed.
- **It gains at most +20 points.** Most likely less: a repaired query can run and still be wrong.
- **Categories it should improve:** `count`, `time`, `ranking`, `renamed_category`, `company_name` and `rate`, which hold most of those 20.
- **What it costs:** one more LLM call on about a fifth of the questions.

## What the LLM sees

The same context as s2 for the first try. Print it with `uv run python -m architecture.s3_sql_repair.context --dataset sample`. After unusable SQL, the conversation continues with the model's own reply and then:

```text
That SQL didn't work: unknown column: Column 'sub_issue' could not be resolved. Line: 1, Col: 51

Write a corrected query that answers the same question. Use only the tables and columns described above.

Reply with one DuckDB SQL query in a ```sql code block, and nothing else.
```

Each failed try (its reply, SQL and error) is saved in the run file under `attempts`. `uv run python eval/report.py --show <run file> <case id>` prints them in order.

## Tweaks

| Change (the `--note`) | Why | Effect |
|---|---|---|
| first version | one repair try after unusable SQL | 64%, +9 points over s2 on the first 100 (full · llama3.2, 2026-12-05) |
| benchmark v2: 150 questions on the frozen drafts; s2's about sentence now says every complaint | s2's out-of-date about paragraph, which s3 shows too ([s2's README](../s2_semantic_layer/README.md#points-to-review)) | 40% on all 150, +6 points over s2 (full · llama3.2, run `20261206T002331Z`) |

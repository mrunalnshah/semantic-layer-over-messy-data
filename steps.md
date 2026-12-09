# Steps: build the end-to-end skeleton

> **Historical guide.** This is how the placeholder skeleton was built (Steps 0–5). The data pipeline and query modules have since replaced the placeholders: for today's commands see the [README](README.md); for the data and cleaning rules see [docs/data.md](docs/data.md).
>
> **Paths have moved since (2026-12-03).** The dbt project is now `architecture/s1_clean_tables/dbt/`, built by `python -m pipeline` (not `dbt` directly). The context builder became one `context.py` per architecture in `architecture/`. `eval/questions.yaml` became `eval/cases.yaml`, and the benchmark runs with `eval/run.py`. See [architecture/README.md](architecture/README.md) and [eval/README.md](eval/README.md). The `pipeline/dbt/` commands below are history: don't run them. A `pipeline/dbt/` folder left on your disk is unused; delete it.

From raw CSV to evaluation report, one stage at a time. Each step gives the files to create, the commands to run, and a check that tells you it worked. The [README](README.md) and [docs/](docs/architecture.md) explain the design; this file builds it.

- Run every command from the project root (the folder holding `pyproject.toml`). They work on macOS, Linux and Windows.
- Every module is a placeholder. A low score is fine; a crash is not.
- When a step's check passes, commit and tick the step in context.md's Progress list.

Shortcut: `cfpb-semantic-layer.zip` holds every file below. Unzip it into the project root from a terminal, so the hidden `.gitignore` comes along (macOS/Linux: `unzip -o cfpb-semantic-layer.zip -d .`, Windows: `Expand-Archive cfpb-semantic-layer.zip -DestinationPath . -Force`), then run each step's commands in order.

| Step | Builds | Done when |
|---|---|---|
| [0](#step-0-tools-and-data) | tools, data | versions print; `data/complaints.csv` exists |
| [1](#step-1-skeleton-and-raw-data-in-duckdb) | skeleton, raw table | `raw_complaints` has 10,000 rows |
| [2](#step-2-dbt-passthrough) | dbt model, semantic-layer stub | `complaints` has 10,000 rows |
| [3](#step-3-query-time) | the 8 query modules, `ask()`, chat UI | a question gets SQL and an answer |
| [4](#step-4-evaluation) | benchmark, pytest, promptfoo | an accuracy is printed |
| [5](#step-5-github-actions) | CI on GitHub | the check on GitHub is green |

## Final layout

```
.
├── README.md                     front door: what it is, how to run it
├── context.md                    where it stands: decisions, progress
├── steps.md                      this file
├── docs/
│   ├── architecture.md           how it's built
│   └── evaluation.md             how it's measured
├── pyproject.toml                packages and settings
├── .gitignore
├── data/                         gitignored, except sample.csv
│   ├── complaints.csv            the raw download (Step 0)
│   ├── cfpb.duckdb               the database (Steps 1–2)
│   └── sample.csv                500 rows for CI (Step 5)
├── pipeline/                     stage 1: data pipeline
│   ├── __init__.py
│   ├── load.py
│   └── dbt/
│       ├── dbt_project.yml
│       ├── profiles.yml
│       └── models/
│           ├── sources.yml
│           ├── complaints.sql
│           └── semantic_layer.yml
├── query/                        stage 2: query time
│   ├── __init__.py
│   ├── ask.py                    ask(question) → Answer
│   ├── router.py
│   ├── context_builder.py
│   ├── llm.py
│   ├── sql_compiler.py
│   ├── sql_checker.py
│   ├── executor.py
│   ├── answer_composer.py
│   └── chat.py
├── eval/                         stage 3: evaluation
│   ├── questions.yaml
│   ├── score.py
│   ├── test_benchmark.py
│   ├── promptfoo_provider.py
│   ├── promptfooconfig.yaml
│   └── run_promptfoo.py          starts promptfoo on any OS
└── .github/workflows/eval.yml
```

## Step 0: Tools and data

No code yet. Install the tools, then start the download, which is large.

1. uv, which manages Python and packages.
   - macOS/Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
   - Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
2. Ollama, which runs Llama locally. Install it from https://ollama.com, then:
   ```bash
   ollama pull llama3.2
   ollama run llama3.2 "Write SQL that counts the rows in a table called t."
   ```
3. Node.js 20 or newer, from https://nodejs.org. Only promptfoo needs it.
4. Git, plus a GitHub account for Step 5.
5. The data: download https://files.consumerfinance.gov/ccdb/complaints.csv.zip (well over 1 GB). Make the project folder with a `data/` folder inside, and unzip there so you have `data/complaints.csv`. Put the docs (`README.md`, `context.md`, `steps.md` and `docs/`) in the project folder, and write the download date into context.md's Data section: the file changes daily, and this copy is your fixed snapshot.

Done when `uv --version`, `ollama --version`, `node --version` and `git --version` each print a version, the Ollama test replies with some SQL, and `data/complaints.csv` exists.

## Step 1: Skeleton and raw data in DuckDB

`pyproject.toml` lists the packages for every stage, so one `uv sync` installs everything and any version conflict shows up now rather than at Step 4. `load.py` copies the CSV into the table `raw_complaints` without changing it: every column stays text. The two `__init__.py` files make `pipeline/` and `query/` importable.

#### `pyproject.toml`

```toml
[project]
name = "cfpb-semantic-layer"
version = "0.1.0"
description = "Trusted answers from messy data: a semantic layer over the CFPB complaint data."
requires-python = ">=3.12,<3.13"
dependencies = [
    "duckdb",      # 1 load.py, 2 executor
    "dbt-duckdb",  # 1 dbt models (brings dbt-core)
    "ollama",      # 2 llm
    "sqlglot",     # 2 sql_checker
    "chainlit",    # 2 chat UI
    "pyyaml",      # 3 reads questions.yaml
    "pytest",      # 3 benchmark
]

# Installs pipeline/ and query/ as packages, so `from query.ask import ask` works from
# anywhere (Chainlit, pytest, promptfoo), not only when Python starts in the project root.
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["pipeline", "query"]

[tool.pytest.ini_options]
testpaths = ["eval"]
pythonpath = ["eval"]  # lets the benchmark import eval/score.py as `score`
```

#### `.gitignore`

```gitignore
# Python and uv
.venv/
__pycache__/

# Data is too big for git. Only a small sample for CI (Step 5) is committed.
data/*
!data/sample.csv

# Generated by dbt and Chainlit
pipeline/dbt/target/
pipeline/dbt/logs/
.user.yml
.chainlit/
.files/
chainlit.md
```

#### `pipeline/__init__.py`

```python
"""Stage 1, data pipeline: the raw CSV into DuckDB (load.py), then dbt models and the semantic layer (dbt/)."""
```

#### `pipeline/load.py`

```python
"""Stage 1: copies the raw CFPB CSV into DuckDB as the table `raw_complaints`.

The copy is faithful: every column stays text, and nothing is renamed or cleaned.
All cleaning lives in dbt, so this file doesn't change when the cleaning rules do.

Run from the project root:
    uv run python -m pipeline.load                    # data/complaints.csv, first 10,000 rows
    uv run python -m pipeline.load --limit 1000000    # experiment size
"""

import argparse
from pathlib import Path

import duckdb

# The one database file for every stage. Python modules import DB_PATH from here;
# pipeline/dbt/profiles.yml can't import Python, so it repeats the path.
DB_PATH = Path(__file__).resolve().parents[1] / "data" / "cfpb.duckdb"


def load(csv_path: Path, limit: int) -> int:
    """Replaces `raw_complaints` with the first `limit` rows of the CSV. Returns the row count."""
    DB_PATH.parent.mkdir(exist_ok=True)
    with duckdb.connect(str(DB_PATH)) as con:
        con.execute("DROP TABLE IF EXISTS raw_complaints")
        con.read_csv(str(csv_path), all_varchar=True).limit(limit).create("raw_complaints")
        return con.execute("SELECT count(*) FROM raw_complaints").fetchone()[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Copy the CFPB CSV into DuckDB.")
    parser.add_argument("csv", nargs="?", type=Path, default=DB_PATH.parent / "complaints.csv")
    parser.add_argument("--limit", type=int, default=10_000, help="rows to copy (default: 10,000)")
    args = parser.parse_args()
    print(f"Loaded {load(args.csv, args.limit):,} rows into {DB_PATH}")
```

#### `query/__init__.py`

```python
"""Stage 2, query time: ask(question) -> Answer (ask.py), with one module per box in the diagram."""
```


Run:

```bash
uv sync
uv run python -m pipeline.load
uv run python -c "import duckdb; print(duckdb.connect('data/cfpb.duckdb', read_only=True).sql('DESCRIBE raw_complaints'))"
```

The first `uv sync` downloads Python 3.12 and every package, so give it a few minutes. The load should print `Loaded 10,000 rows into …/data/cfpb.duckdb`.

Done when the load prints 10,000 rows and `DESCRIBE` lists the CSV's columns, all `VARCHAR`, under their original names such as `Date received` and `Timely response?`. That is "raw stays raw": cleaning is dbt's job.

Save your work:

```bash
git init
git status
git add .
git commit -m "Step 1: skeleton, raw data in DuckDB"
```

Before committing, check that `git status` does not list `data/complaints.csv`. `uv.lock` does get committed: it pins exact versions, so teammates get the same install.

## Step 2: dbt passthrough

dbt reads `raw_complaints` (declared as a source) and builds `complaints`, for now an unchanged copy built as a view. `semantic_layer.yml` is where table, column and metric definitions will live; today it holds one description. dbt must run from `pipeline/dbt/`, because `profiles.yml` locates the database relative to that folder; `uv run --directory pipeline/dbt` does that from the project root.

#### `pipeline/dbt/dbt_project.yml`

```yaml
# dbt project: turns raw_complaints into modeled tables and holds the semantic layer.
# Always run dbt from this folder, because profiles.yml uses a path relative to it:
#   uv run --directory pipeline/dbt dbt run
name: cfpb
version: "1.0.0"
profile: cfpb
model-paths: ["models"]
```

#### `pipeline/dbt/profiles.yml`

```yaml
# Where dbt builds: the same DuckDB file as DB_PATH in pipeline/load.py.
# The path is relative to this folder.
cfpb:
  target: dev
  outputs:
    dev:
      type: duckdb
      path: ../../data/cfpb.duckdb
```

#### `pipeline/dbt/models/sources.yml`

```yaml
# Tables dbt reads but doesn't build: what pipeline/load.py loaded, untouched.
version: 2

sources:
  - name: raw
    schema: main
    tables:
      - name: raw_complaints
```

#### `pipeline/dbt/models/complaints.sql`

```sql
-- One row per complaint. Placeholder: an unchanged copy of the raw table.
-- Cleaning rules go here, or in models this one selects from.
select * from {{ source('raw', 'raw_complaints') }}
```

#### `pipeline/dbt/models/semantic_layer.yml`

```yaml
# The semantic layer: what each table and column means, and (later) metric definitions.
# query/context_builder.py will read this file; the placeholder doesn't yet.
version: 2

models:
  - name: complaints
    description: One row per consumer complaint sent to a company. Placeholder copy of the raw CSV.
```


Run:

```bash
uv run --directory pipeline/dbt dbt debug
uv run --directory pipeline/dbt dbt run
uv run python -c "import duckdb; print(duckdb.connect('data/cfpb.duckdb', read_only=True).sql('SELECT count(*) FROM complaints'))"
```

Done when `dbt debug` ends with `All checks passed!`, `dbt run` reports `PASS=1`, and the count is 10,000.

```bash
git add .
git commit -m "Step 2: dbt passthrough"
```

## Step 3: Query time

One file per box in the diagram, each exposing one function; `ask.py` calls them in the diagram's order, and the chat UI calls only `ask()`. Two seams matter most for the research: `context_builder.py` is the only module that should change between setups, and `sql_compiler.py` owns the reply format the prompt asks for. Ollama must be running.

#### `query/router.py`

```python
"""Router: decides which path a question takes through the system.

What it should decide is an open question (see context.md). Until then there is one
path, "sql", and every question takes it.
"""


def route(question: str) -> str:
    """Returns the name of the path `question` takes. Placeholder: always "sql"."""
    return "sql"
```

#### `query/context_builder.py`

```python
"""Context builder: picks what the LLM is told about the data for a given question.

This is the only module that differs between setups (raw schema, clean tables, clean
tables + semantic layer). Keeping everything else fixed is what makes the comparison fair.
"""

from query import executor


def build_context(question: str, route: str) -> str:
    """Returns the context for `question` as prompt text.

    Placeholder: ignores both arguments and describes the `complaints` table as a
    CREATE TABLE statement. Column names are quoted because the raw ones contain
    spaces and question marks.
    """
    _, rows = executor.run("DESCRIBE complaints")
    columns = ",\n".join(f'  "{name}" {column_type}' for name, column_type, *_ in rows)
    return f"CREATE TABLE complaints (\n{columns}\n);"
```

#### `query/llm.py`

```python
"""LLM: turns a question plus context into the model's reply, using Llama on Ollama.

Owns the prompt and the model call. The prompt is the same for every setup; only the
context changes. The reply format comes from the SQL compiler, which has to parse it.
"""

import os

import ollama

from query.sql_compiler import REPLY_FORMAT

MODEL = os.environ.get("LLM_MODEL", "llama3.2")  # CI sets a smaller one

PROMPT = """Answer the question using this DuckDB database.

{context}

Question: {question}

{reply_format}"""


def generate(question: str, context: str) -> str:
    """Returns the model's raw reply. Raises if Ollama isn't running or lacks MODEL."""
    prompt = PROMPT.format(context=context, question=question, reply_format=REPLY_FORMAT)
    response = ollama.chat(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}],
        options={"temperature": 0},  # same input, same reply, so reruns are comparable
    )
    return response["message"]["content"]
```

#### `query/sql_compiler.py`

````python
"""SQL compiler: turns the LLM's reply into one SQL string.

The LLM writes plain SQL (team decision), so compiling means finding the SQL in the
reply. This module owns the reply format: REPLY_FORMAT is what the prompt asks for and
compile_sql parses exactly that, so the two change together, here.
"""

import re

REPLY_FORMAT = "Reply with one DuckDB SQL query in a ```sql code block, and nothing else."

_CODE_BLOCK = re.compile(r"```[\w-]*[ \t]*\r?\n(.*?)```", re.DOTALL)


def compile_sql(reply: str) -> str:
    """Returns the SQL in `reply`: the first code block, or the whole reply if it has none."""
    match = _CODE_BLOCK.search(reply)
    sql = match.group(1) if match else reply  # small models sometimes skip the code block
    return sql.strip().rstrip(";")
````

#### `query/sql_checker.py`

```python
"""SQL checker: makes sure the SQL is one valid read-only query before DuckDB sees it.

Uses SQLGlot with the DuckDB dialect. The read-only connection in executor.py is the
real safety net; this check rejects bad SQL early, with a clear reason.
"""

import sqlglot
from sqlglot import exp


def check_sql(sql: str) -> str:
    """Returns `sql` if it is exactly one SELECT-style query.

    Raises a SQLGlot error if the SQL doesn't parse, and ValueError if it isn't exactly
    one read query. Returning the SQL leaves room to rewrite it here later (say, to fix
    the dialect) without changing callers.
    """
    statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    if len(statements) != 1:
        raise ValueError(f"expected one SQL statement, found {len(statements)}")
    if not isinstance(statements[0], exp.Query):
        raise ValueError(f"only read queries are allowed, not {statements[0].key.upper()}")
    return sql
```

#### `query/executor.py`

```python
"""Executor: runs SQL against the DuckDB file and returns the result.

Every call opens a fresh read-only connection, so generated SQL can never change the
data, and dbt can rebuild the database whenever no query is running.
"""

import duckdb

from pipeline.load import DB_PATH


def run(sql: str) -> tuple[list[str], list[tuple]]:
    """Runs one query and returns (column names, rows). Raises duckdb.Error if it fails."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        result = con.execute(sql)
        return [column[0] for column in result.description], result.fetchall()
```

#### `query/answer_composer.py`

```python
"""Answer composer: turns a query result into the answer the user sees.

`Answer` is also what ask() returns, so the UI and the evals read only its fields.
"""

from dataclasses import dataclass, field


@dataclass
class Answer:
    text: str                                              # the answer in words
    sql: str = ""                                          # the SQL that produced it
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)  # choices made for the user
    error: str | None = None                               # why the SQL was unusable


def compose(question: str, sql: str, columns: list[str], rows: list[tuple]) -> Answer:
    """Builds the Answer for a query result.

    Placeholder: ignores `question`. A single cell is the answer; anything else is
    summarized by its row count.
    """
    if len(columns) == 1 and len(rows) == 1:
        text = str(rows[0][0])
    else:
        text = f"Returned {len(rows):,} row(s)."
    return Answer(text=text, sql=sql, columns=columns, rows=rows)
```

#### `query/ask.py`

```python
"""ask(question) -> Answer: the one entry point for query time.

The chat UI, pytest and promptfoo call only this, so any step below can be rewritten
without touching them. The steps run in the diagram's order.

Try it from the project root:
    uv run python -m query.ask "How many complaints are there?"
"""

import sys

from query import answer_composer, context_builder, executor, llm, router, sql_checker, sql_compiler
from query.answer_composer import Answer


def ask(question: str) -> Answer:
    """Answers `question`.

    Unusable SQL (doesn't parse, isn't a read query, fails in DuckDB) comes back as an
    Answer with `error` set: for an LLM system that's a normal outcome, and the evals
    count it as wrong. Infrastructure failures (Ollama down, no database) raise, because
    nothing works until they're fixed and a low score shouldn't hide them.
    """
    route = router.route(question)
    context = context_builder.build_context(question, route)
    reply = llm.generate(question, context)
    sql = sql_compiler.compile_sql(reply)
    try:
        sql = sql_checker.check_sql(sql)
        columns, rows = executor.run(sql)
    except Exception as error:
        return Answer(
            text=f"Couldn't answer: {error}",
            sql=sql,
            error=f"{type(error).__name__}: {error}",
        )
    return answer_composer.compose(question, sql, columns, rows)


if __name__ == "__main__":
    answer = ask(" ".join(sys.argv[1:]) or "How many complaints are there?")
    print(f"SQL:    {answer.sql or '(none)'}\nAnswer: {answer.text}")
```

#### `query/chat.py`

````python
"""Chat UI (Chainlit): shows each answer with its SQL, result table and assumptions.

Run from the project root, then open http://localhost:8000:
    uv run chainlit run query/chat.py
"""

import chainlit as cl

from query.answer_composer import Answer
from query.ask import ask

MAX_ROWS_SHOWN = 20  # display limit only; the Answer keeps every row
MAX_CELL_CHARS = 80  # complaint narratives can run to pages


@cl.on_message
async def on_message(message: cl.Message) -> None:
    answer = await cl.make_async(ask)(message.content)  # ask() blocks; keep it off the event loop
    await cl.Message(content=to_markdown(answer)).send()


def to_markdown(answer: Answer) -> str:
    """Renders an Answer as one Markdown message."""
    parts = [f"**{answer.text}**"]
    if answer.sql:
        parts.append(f"```sql\n{answer.sql}\n```")
    if answer.columns:
        parts.append(_table(answer.columns, answer.rows[:MAX_ROWS_SHOWN]))
        if len(answer.rows) > MAX_ROWS_SHOWN:
            parts.append(f"Showing {MAX_ROWS_SHOWN} of {len(answer.rows):,} rows.")
    parts.append("Assumptions: " + ("; ".join(answer.assumptions) or "none"))
    return "\n\n".join(parts)


def _table(columns: list[str], rows: list[tuple]) -> str:
    """A Markdown table of `rows` under a header of `columns`."""
    lines = [_row(columns), "|" + " --- |" * len(columns)]
    lines += [_row(row) for row in rows]
    return "\n".join(lines)


def _row(values) -> str:
    """One Markdown table row. Pipes and newlines inside values would break the table."""
    cells = []
    for value in values:
        text = str(value).replace("|", "\\|").replace("\n", " ")
        cells.append(text if len(text) <= MAX_CELL_CHARS else text[: MAX_CELL_CHARS - 1] + "…")
    return "| " + " | ".join(cells) + " |"
````


Run:

```bash
uv run python -m query.ask "How many complaints are there?"
uv run chainlit run query/chat.py
```

The first command should print something like `SQL: SELECT count(*) FROM complaints` and `Answer: 10000`; the model's exact SQL may differ. The second starts the chat UI at http://localhost:8000. Ask the same question there, and the reply shows the answer, the SQL, a table and `Assumptions: none`. Stop the server with Ctrl+C.

Done when both work. A wrong answer is fine, and so is `Couldn't answer: …`: that means the model wrote unusable SQL, which is exactly what the evals measure. A traceback is not fine; see [When something breaks](#when-something-breaks).

```bash
git add .
git commit -m "Step 3: query pipeline and chat UI"
```

Chainlit creates `.chainlit/` and `chainlit.md` on its first run; `.gitignore` already skips them.

## Step 4: Evaluation

`questions.yaml` is the benchmark: three placeholder questions, each with gold SQL. `score.py` defines "correct" once: the same rows as the gold SQL, in any order. pytest and promptfoo both read these two files, so they can't disagree. pytest fails only if accuracy is below `MIN_ACCURACY` (0 for now) or if the system is down. promptfoo always starts through `run_promptfoo.py`, which hands it the project's Python and works the same on every OS. The third question often fails because the model returns a percentage (97.5) where the gold SQL returns a fraction (0.975), the kind of ambiguity a metric defined in the semantic layer should remove.

#### `eval/questions.yaml`

```yaml
# The benchmark. Each item is one question and its gold SQL: the query that answers it
# correctly. pytest and promptfoo both read this file, so they always test the same thing.
# (The `vars:` nesting is promptfoo's test-case format.)

- description: count all complaints
  vars:
    question: How many complaints are there?
    gold_sql: SELECT count(*) FROM complaints

- description: complaints per product
  vars:
    question: How many complaints are there for each product?
    gold_sql: SELECT "Product", count(*) FROM complaints GROUP BY "Product"

- description: on-time response rate
  vars:
    question: What share of complaints got a timely response?
    gold_sql: SELECT avg(CASE WHEN "Timely response?" = 'Yes' THEN 1 ELSE 0 END) FROM complaints
```

#### `eval/score.py`

```python
"""What "correct" means, defined once for both evals (pytest and promptfoo).

Execution accuracy: the system's SQL is correct if it returns the same rows as the gold
SQL. Row order and column names don't matter; the values in each row, in order, do.
"""

from query.executor import run


def same_result(sql: str, gold_sql: str) -> bool:
    """True if `sql` returns exactly the rows `gold_sql` returns, in any order.

    SQL that fails to run is simply wrong. Gold SQL must run: if it fails, the benchmark
    itself is broken, so that error is raised instead of being scored.
    """
    expected = run(gold_sql)[1]
    try:
        actual = run(sql)[1]
    except Exception:
        return False
    return sorted(actual, key=repr) == sorted(expected, key=repr)


def get_assert(output: str, context: dict) -> bool:
    """promptfoo's entry point for a Python assertion; `output` is the SQL our system ran."""
    return same_result(output, context["vars"]["gold_sql"])
```

#### `eval/test_benchmark.py`

```python
"""Benchmark: runs each question in questions.yaml through ask() and reports accuracy.

Fails if accuracy is below MIN_ACCURACY or if the system is down (ask() raises then), so
a weak placeholder passes but a broken one doesn't. Raise MIN_ACCURACY as the system
improves; it then catches regressions.

Run from the project root (-s shows the per-question report):
    uv run pytest eval -s
"""

from pathlib import Path

import yaml

from query.ask import ask
from score import same_result

MIN_ACCURACY = 0.0
CASES = yaml.safe_load((Path(__file__).parent / "questions.yaml").read_text(encoding="utf-8"))


def test_benchmark():
    correct = 0
    for case in CASES:
        question, gold_sql = case["vars"]["question"], case["vars"]["gold_sql"]
        answer = ask(question)
        ok = same_result(answer.sql, gold_sql)
        correct += ok
        print(f"\n{'PASS' if ok else 'FAIL'}  {question}\n      {answer.sql or answer.error}")
    accuracy = correct / len(CASES)
    print(f"\nExecution accuracy: {accuracy:.0%} ({correct}/{len(CASES)})")
    assert accuracy >= MIN_ACCURACY
```

#### `eval/promptfoo_provider.py`

```python
"""promptfoo provider: lets promptfoo call our system like any other model.

promptfoo calls call_api() once per test, with the question as the prompt. We return the
SQL our system ran, and score.py judges it.
"""

from query.ask import ask


def call_api(prompt: str, options: dict, context: dict) -> dict:
    return {"output": ask(prompt).sql}
```

#### `eval/promptfooconfig.yaml`

```yaml
# promptfoo: runs each benchmark question through our system and scores it with score.py.
# Paths below are relative to this file. Run it from the project root through the launcher,
# which adds this config and the project's Python:
#   uv run python eval/run_promptfoo.py eval
#   uv run python eval/run_promptfoo.py view
description: CFPB semantic layer benchmark

prompts:
  - "{{question}}"

providers:
  - id: file://promptfoo_provider.py
    label: cfpb-system

tests: file://questions.yaml

defaultTest:
  assert:
    - type: python
      value: file://score.py
```

#### `eval/run_promptfoo.py`

```python
"""Runs promptfoo with this project's Python, the same way on every OS.

promptfoo is a Node tool that starts Python to run our provider and scorer. Started by
hand, it goes wrong in two ways: it can pick a Python that lacks our packages, and on
Windows `uv run npx` can't start npx at all (npx is a .cmd script there, not a program).
This file handles both, so there is one command everywhere. Run from the project root:
    uv run python eval/run_promptfoo.py eval    # score every question
    uv run python eval/run_promptfoo.py view    # browse the results (Ctrl+C stops it)
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

CONFIG = Path(__file__).with_name("promptfooconfig.yaml")


def run_promptfoo(args: list[str]) -> int:
    """Runs `promptfoo <args>` through npx and returns its exit code.

    For `eval`, adds our config and --no-cache, because a cached output would hide code
    changes. Exits with a message if Node.js isn't installed.
    """
    npx = shutil.which("npx")  # unlike uv, this also finds npx.cmd on Windows
    if npx is None:
        sys.exit("npx not found: install Node.js 20+ from https://nodejs.org, then open a new terminal.")
    if args[:1] == ["eval"]:
        args = [*args, "-c", str(CONFIG), "--no-cache"]
    env = {**os.environ, "PROMPTFOO_PYTHON": sys.executable}  # this venv, which has our packages
    try:
        # --yes skips npx's install prompt, which would otherwise hang CI.
        return subprocess.call([npx, "--yes", "promptfoo@latest", *args], env=env)
    except KeyboardInterrupt:  # Ctrl+C is how `view` normally stops; no traceback for that
        return 130


if __name__ == "__main__":
    sys.exit(run_promptfoo(sys.argv[1:]))
```


Run:

```bash
uv run pytest eval -s
uv run python eval/run_promptfoo.py eval
uv run python eval/run_promptfoo.py view
```

pytest prints PASS or FAIL for each question, then `Execution accuracy: …`, and the test passes. promptfoo prints a results table; it exits with code 100 when any question fails, which is expected here. `view` opens the results in your browser; stop it with Ctrl+C.

Done when pytest passes with an accuracy printed and `promptfoo view` shows all three questions.

```bash
git add .
git commit -m "Step 4: evals"
```

## Step 5: GitHub Actions

CI can't download the full CSV or run a large model, so it uses a 500-row sample committed to the repository and the 1B Llama. The workflow rebuilds the database from the sample, then runs both evals. `PROMPTFOO_FAILED_TEST_EXIT_CODE: "0"` keeps a low score from failing the build; pytest still fails it if the system is broken.

1. Make the sample once:

   ```bash
   uv run python -c "import duckdb; duckdb.read_csv('data/complaints.csv', all_varchar=True).limit(500).write_csv('data/sample.csv', header=True)"
   ```

2. Add the workflow:

#### `.github/workflows/eval.yml`

```yaml
# Reruns the whole system on every push: sample CSV → DuckDB → dbt → pytest → promptfoo.
# Uses the committed 500-row sample and the 1B Llama, so a run takes minutes.
name: eval

on:
  push:
  workflow_dispatch:

jobs:
  eval:
    runs-on: ubuntu-latest
    env:
      LLM_MODEL: llama3.2:1b
      PROMPTFOO_FAILED_TEST_EXIT_CODE: "0"  # a low score is a result, not a broken build
    steps:
      - uses: actions/checkout@v5
      - uses: astral-sh/setup-uv@v7
      - uses: actions/setup-node@v6
        with:
          node-version: 22

      - name: Install dependencies
        run: uv sync --locked  # fails if uv.lock is out of date with pyproject.toml

      - name: Start Ollama and pull the model
        run: |
          curl -fsSL https://ollama.com/install.sh | sh
          ollama serve > /dev/null 2>&1 &  # no-op if the installer already started the service
          timeout 60 sh -c 'until curl -sf http://localhost:11434/api/tags > /dev/null; do sleep 1; done'
          ollama pull "$LLM_MODEL"

      - name: "Stage 1: build the database from the sample"
        run: |
          uv run python -m pipeline.load data/sample.csv
          uv run --directory pipeline/dbt dbt run

      - name: "Stage 3: pytest benchmark"
        run: uv run pytest eval -s

      - name: "Stage 3: promptfoo scores"
        run: uv run python eval/run_promptfoo.py eval
```


3. Create an empty repository on GitHub (no README, no .gitignore), then push:

   ```bash
   git add .
   git commit -m "Step 5: CI"
   git branch -M main
   git remote add origin https://github.com/YOUR-NAME/YOUR-REPO.git
   git push -u origin main
   ```

Done when the repository's Actions tab shows the `eval` run with a green check. A run takes a few minutes; the pytest step's log shows the accuracy.

## When something breaks

| Symptom | Likely cause | Fix |
|---|---|---|
| `uv sync` reports a version conflict | two packages pin a shared dependency differently (dbt and Chainlit are the usual pair) | give dbt its own environment: remove `dbt-duckdb` from `pyproject.toml`, then `uv tool install dbt-core --with dbt-duckdb`; the dbt commands stay the same |
| the load stops with a CSV error naming a line | a malformed row in the raw file | load fewer rows (`--limit` below that line) and record the row in context.md: it's a cleaning finding |
| `Could not set lock on file` | another process has the database open for writing (dbt, `load.py`, a Python shell) | close it and rerun; DuckDB allows one writer at a time |
| `Could not find profile named 'cfpb'` | dbt ran outside `pipeline/dbt/` | use `uv run --directory pipeline/dbt dbt …` |
| `Table with name complaints does not exist` | dbt hasn't built it yet | run Step 2 |
| connection refused / `ConnectionError` from Ollama | Ollama isn't running | open the Ollama app, or run `ollama serve` |
| `model "llama3.2" not found` | the model isn't pulled | `ollama pull llama3.2` |
| `No module named 'query'` | the project isn't installed, or Python ran outside uv | `uv sync`, then run commands through `uv run` |
| `npx not found` from `run_promptfoo.py` | Node.js isn't installed, or this terminal was opened before it was | install Node.js 20+ from https://nodejs.org, then open a new terminal (in VS Code, restart it) |
| promptfoo crashes on start with `ERR_MODULE_NOT_FOUND` for a file inside `npm-cache\_npx` | npx's downloaded copy of promptfoo is incomplete (an interrupted download, or antivirus blocking files while npm unpacks them) | delete the `_npx` folder in npm's cache, then rerun; Windows: `Remove-Item -Recurse -Force "$env:LOCALAPPDATA\npm-cache\_npx"`, macOS/Linux: `rm -rf ~/.npm/_npx` |
| `Failed to spawn: npx` | promptfoo was started with `uv run npx`, which can't start npx on Windows | use `uv run python eval/run_promptfoo.py eval` |
| promptfoo: `No module named 'duckdb'` (or `'query'`) | promptfoo was started by hand and picked a Python outside the project | start it through `eval/run_promptfoo.py` |

## After setup

The everyday commands are in the [README](README.md). The research starts with context.md's backlog: change one module, rerun the evals, record the result.

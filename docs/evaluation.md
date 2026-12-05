# Evaluation

The experiment in one page. The details (case format, scoring rules, failure types, flags) are in [eval/README.md](../eval/README.md).

Same questions, same data, same model, same SQL path; only the **architecture** changes: its tables, what the LLM is told about them, and optionally the prompt. The score is execution accuracy against answers frozen per dataset.

## Experiment

```mermaid
flowchart LR
    QS["cases.yaml<br/>150 questions: messy data + real users<br/>gold SQL per part, on the raw table + definitions"]
    subgraph ARCHS ["Architectures: architecture/*"]
        A0["s0 raw schema"]
        A1["s1 clean star schema"]
        A2["s2 clean + semantic layer"]
        AN["aN yours"]
    end
    SYS["shared and fixed: model + options,<br/>SQL extraction, checks, execution,<br/>time limit, router bypassed"]
    OUT["results/runs/*.json<br/>→ results/REPORT.md"]
    QS --> A0 & A1 & A2 & AN
    A0 & A1 & A2 & AN --> SYS
    SYS --> OUT
```

What each architecture may change and what it may not: [architecture/README.md](../architecture/README.md#what-an-architecture-may-change-and-what-it-may-not).

## Scoring one question

```mermaid
flowchart LR
    Q["question"] --> ASK["ask(question, architecture)<br/>router bypassed"] --> SQL["architecture's SQL"] --> R1["run on its tables"]
    G["gold SQL, one per part"] --> R2["run once on raw_complaints<br/>+ definitions (freeze.py)"] --> FZ[("frozen answer per part<br/>+ data and definitions fingerprints")]
    R1 --> CMP{"same rows and values<br/>as every part?"}
    FZ --> CMP
    CMP -->|"every part"| PASS["PASS"]
    CMP -->|"some parts"| MP["FAIL missing_parts"]
    CMP -->|"none"| WR["FAIL wrong_result"]
    SQL -->|"no SQL, won't parse, unknown table or column,<br/>DuckDB error, timeout"| ET["FAIL with its type"]
```

Defined once, in [eval/score.py](../eval/score.py). The check is strict about values and lenient about presentation: column names, column order, extra columns and row order don't count. A percentage never matches a fraction. Most questions have one part. A question that asks several things ("how many..., and which 3...?") passes only when every part is answered, and the report shows how many parts each architecture answered.

**Judging a step.** Accuracy decides which step is built on. Each step is also compared question by question with the step it builds on: the questions it won and lost, and McNemar's exact test on those two counts. A change that luck could explain (a 5% chance or more) is marked "within noise" and isn't claimed as progress (decided 2026-12-05). Every metric the report shows, and the component metrics planned with each step: [design.md](design.md#metrics).

Gold SQL reads only the untouched raw table and, for words like "serious", the approved definitions (schema `definitions`, from [definitions/](../definitions/README.md)). It does whatever cleaning the question needs itself. So the truth doesn't depend on any architecture's cleaning, and one frozen answer applies to every architecture. This closes the old open question about per-setup gold SQL.

## Question sets

| Set | Questions | What they test |
|---|--:|---|
| `messy_data` | 100 (q001–q100) | one mess in the data each: renamed products, text dates, masked ZIPs, company names |
| `real_users` | 50 (q101–q150) | questions as people ask them: nicknames, "last year", "serious", "safest", several questions in one (13 have several parts) |

48 of the real-user questions use a vague word with one written-down meaning ([definitions/terms.yaml](../definitions/terms.yaml)). The report shows accuracy with and without them, because an architecture that hasn't been told what "serious" means can't be expected to guess it. That gap is what step s4 (definitions) should close.

## Runners

```mermaid
flowchart LR
    Y["cases.yaml + answers/"]
    RUN["eval/run.py<br/>the benchmark"]
    PT["pytest<br/>test_benchmark.py"]
    S["score.py"]
    J["results/runs/*.json"]
    REP["report.py<br/>results/REPORT.md"]
    PF["promptfoo viewer<br/>replays run files"]
    SMOKE["smoke checks:<br/>wired up and trustworthy,<br/>never gated on a score"]
    Y --> RUN & PT
    RUN & PT --> S
    RUN --> J --> REP
    J --> PF
    PT --> SMOKE
```

## Datasets

| | `full` | `sample` |
|---|---|---|
| Data | every complaint in `data/complaints.csv` (19,028,339 in the team's snapshot) | the committed 500-row `data/sample.csv` |
| Where | local runs: the research numbers, committed under `results/` | CI and quick checks |
| Model | `llama3.2` (3B) | `llama3.2:1b` in CI |

Each dataset has its own frozen answers, tied to the data's and the definitions' fingerprints. The report never puts runs on different data, definitions, models or cases in one comparison.

## CI on every push

```mermaid
flowchart LR
    PUSH["git push"] --> ENV["uv sync (locked)<br/>Ollama + llama3.2:1b"] --> DATA["sample.csv → DuckDB<br/>→ build every architecture"] --> PT["pytest<br/>smoke checks"] --> RUN["eval/run.py<br/>first 10 cases"] --> ART["run + report<br/>uploaded as an artifact"]
```

A low score never fails CI; a broken system always does.

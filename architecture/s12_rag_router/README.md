# s12: Router between SQL and RAG

*Author: Mark Wagh · Builds on: [s11](../s11_complaint_rag/) · Tables: s5's (`s5_ready_tables`) · Pipeline: `repair: 1`, `plan: true`, `checks: true`, `verify: true`, `rag: routed`*

## Idea

s10 answers with SQL: exact, but only what a query can count. s11 answers from complaint profiles: it can describe and explain, but only with the numbers a profile holds. s12 routes each part of the plan to the one that fits.

## How it answers

```mermaid
flowchart TB
    Q(["question"]) --> PLAN["plan · s6, s9<br/>match names · s7"]
    PLAN --> R["route each part<br/>one LLM call, JSON"]:::added
    R -->|"sql: an exact count, share,<br/>list or ranking"| SQL["code or model writes SQL · s6<br/>checks · s8, answer check · s10"]
    R -->|"rag: describe, summarize,<br/>explain, judge"| RAG["complaint profiles · s11"]
    R -->|"none: predictions, advice,<br/>facts not in the data"| OUT["the plan's one-line reason · s6"]
    RAG -->|"the profiles can't answer it"| SQL
    SQL --> BUILD["build the answer · s6"]
    RAG --> BUILD
    OUT --> BUILD
    BUILD --> A(["answer"])
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
```

- **One router call per question**, after the plan, routing all its parts at once (JSON `{"routes": [...]}`, temperature 0, seed 42). Five made-up examples in the prompt, never benchmark questions.
- **Held to the plan.** A part the plan put in scope is never left unanswered ("none" becomes "sql"); a part the plan put out of scope can go to RAG but not to SQL ("sql" becomes "none"). So "why" parts, which s6 puts out of scope, can now get an answer from the profiles.
- **Falls back.** An in-scope part sent to RAG that the profiles can't answer goes the SQL path, and the run file keeps the RAG try (`rag_tried`). An unreadable router reply routes every part the way s10 did.
- **Same index as s11:** s12's `documents` is s11's, so they share one Qdrant collection.
- The shared code is in `query/part_router.py`, behind `pipeline: rag: routed`. The run file records each question's routes in `plan.routes`.

## Hypothesis

On the benchmark, about s10's score: nearly every question asks for an exact number, so a good router sends them to SQL (s11's losses should not repeat), and the gains are the few questions that ask what people complain about. A router mistake costs a question either way. It is the step for the chat app's real users, who ask "why" and "is it safe" as often as "how many". It adds one call per question (about 1–2 s), plus RAG's call for each part routed there.

## Tweaks

| Change (the `--note`) | Why | Effect |
|---|---|---|
| first version | | not yet run |

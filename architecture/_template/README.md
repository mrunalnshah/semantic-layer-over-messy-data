# sN_short_name: one line saying what it does

*Author: Your Name · Builds on: `s0_raw_schema` (or the architecture you started from) · Tables: `raw` | `self` | `<architecture>`*

> Template: copy this folder (`cp -r architecture/_template architecture/sN_short_name`), then replace every part of this README. [architecture/README.md](../README.md) explains the contract and the fairness rules.

## Idea

Two or three sentences: what this architecture changes, and why that should help an LLM write correct SQL over this data.

## How it answers

A diagram of the whole path at this step, with what you add in yellow, so anyone can see what changed. Copy the diagram of the step you build on from [docs/design.md](../../docs/design.md#step-by-step), add your component, and mark it `:::added`. Keep earlier components short ("repair · s3"), and data as blue cylinders (`:::store`). If your step is one of the planned ones (s4 to s9), start from its diagram there and update it to what you built.

```mermaid
flowchart LR
    Q(["question"]) --> CTX["context · s2"] --> LLM["LLM writes SQL"] --> RUN["check and run"] --> A(["answer"])
    NEW["your component"]:::added --> CTX
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
    classDef store fill:#dbeafe,stroke:#1d4ed8,color:#111
```

## Hypothesis

Which questions should it get right that the architecture it builds on gets wrong? Name the benchmark categories you expect to improve ([eval/README.md](../../eval/README.md#categories)), and the ones that might get worse: a longer prompt is slower, and more detail can distract a small model.

## What the LLM sees

A short excerpt of the context. Print the whole thing with `uv run python -m architecture.sN_short_name.context --dataset sample`.

```sql
CREATE TABLE ...
```

## Tables

Only if `tables: self`: what your dbt project builds, model by model, and which messy-data problem each model fixes. Delete this section otherwise.

## Tweaks

What you tried, in order: the change, why, and what it did. Run each version with `--note "<the change>"` and commit its run file under `results/runs/` with the change. [results/REPORT.md](../../results/REPORT.md) then lists every run of this architecture, with its fingerprint, note and accuracy.

| Change (the `--note`) | Why | Effect |
|---|---|---|
| first version | | accuracy x% on full · llama3.2 |

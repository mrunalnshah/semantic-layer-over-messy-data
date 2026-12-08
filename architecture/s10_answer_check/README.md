# s10: Answer check by the model

*Author: Mark Wagh · Builds on: [s9](../s9_worked_examples/) · Tables: s5's (`s5_ready_tables`) · Pipeline: `repair: 1`, `plan: true`, `checks: true`, `verify: true`*

## Idea

s8's checks are rules in code: no rows, the wrong size, a tie, a condition left out. They can't tell that a result that looks fine answers a different question. s10 asks the model itself, once per part, after the answer is final: do this SQL and result answer the whole question?

## How it answers

```mermaid
flowchart TB
    S9["s9: plan, code or model writes SQL, s8 checks"] --> V["model validates:<br/>question + SQL + first rows"]:::added
    V -->|"matches"| A(["answer"])
    V -->|"no, with a reason"| R["model writes SQL once more,<br/>told the reason"]:::added
    R -->|"runs and passes s8's checks"| A
    R -->|"it doesn't"| C["first result, with a caveat"]:::added --> A
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
```

- One validation call per part, structured JSON `{matches, problem}` at the shared temperature 0 and seed.
- "No" needs a stated problem; an unreadable verdict or "no" with no reason leaves the answer alone.
- One retry only. It is kept only if it runs and passes s8's checks; the retry is not validated again.
- The shared code is in `query/plan.py` (`_verify`), behind `pipeline: verify`, off for every earlier step.

## Hypothesis

Should help questions whose result runs but silently drops a condition or the wrong measure: filters, rates, multi-part. Might hurt: a 3B model can approve wrong answers, or reject right ones and a retry makes them worse. It also adds one call per part (about 1 s each). The report's won/lost counts against s9 show which.

## Tweaks

| Change (the `--note`) | Why | Effect |
|---|---|---|
| first version | | not yet run |

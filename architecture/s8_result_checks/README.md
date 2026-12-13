# s8: Result checks

*Author: Mrunal Shah · Builds on: [s7](../s7_name_matching/) · Tables: s5's (`s5_ready_tables`) · Shared prompt for the parts the model writes · Pipeline: `repair: 1`, `plan: true`, `checks: true`*

## Idea

SQL that runs can still answer the wrong question. In s6 and s7, the main loss was code's SQL counting every complaint when the question named a condition the plan's form couldn't hold ("no state recorded"). Only the gold answer can say for sure that a result is wrong, but some signs need no gold. s8 checks each part's result for them before the answer is built:

- **No rows:** a count, list or ranking that came back empty.
- **The wrong size:** the question says how many rows it wants, and the result disagrees. "The top 5" with 3 rows, "which company" with 40, "each year" with 1, "how many" with a list. Or a share below 0, or a percent above 100.
- **A tie at the cut-off:** a "top N" whose last row ties with the next one left out.
- **A condition left out:** code's SQL has no filter at all, but the question has words that are neither common question words, nor the measure's or the grouping's, nor a defined word.

**What happens then** (decided 2026-12-06):
1. A suspicious part goes to the model once more, with the warning at the end of its prompt.
2. The retry is kept if it passes the checks.
3. Otherwise the first result stays, and the answer carries a caveat.

A tie only gets a caveat, since the query isn't wrong.

The checks are a shared switch (`pipeline: checks: true`, in [query/plan.py](../../query/plan.py)). s8's [context.py](context.py) decides what looks wrong (`check_part`).

## How it answers

What s8 adds to [s7](../s7_name_matching/) is in yellow.

```mermaid
flowchart TB
    Q(["question"]) --> PLAN["LLM plans the parts · s6"] --> READ["check the form · s6<br/>match names · s7"]
    READ -->|"code can write it"| CODE["code writes SQL · s6"]
    READ -->|"it can't"| S5["the model writes SQL · s5, s3"]
    CODE --> RUN["run SQL"]
    S5 --> RUN
    RUN --> CHECK["check the result<br/>no rows? wrong size?<br/>a tie? a condition left out?"]:::added
    CHECK -->|"looks right"| BUILD["build the answer · s6"]
    CHECK -->|"a tie"| CAV["caveat"]:::added
    CHECK -->|"suspicious"| RETRY["the model tries once more,<br/>with the warning"]:::added
    RETRY -->|"passes"| BUILD
    RETRY -->|"still suspicious"| KEEP["keep the first result,<br/>with a caveat"]:::added
    CAV --> BUILD
    KEEP --> BUILD
    BUILD --> A(["answer"])
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
```

## Results

One run on the 150 questions (full data, llama3.2, run `20261206T185727Z`, [results/REPORT.md](../../results/REPORT.md)):

- **48.7%, 10 points above s7.** It won 15 questions and lost none: beyond noise (a chance of luck below 0.1%). It's the first gain beyond noise since s3 and the best score of any step.
  - **Messy data: 53%, up from 39%.** 14 won, none lost.
  - **Real users: 40%, up from 38%.** 1 won, none lost.
- **The checks fired on 35 questions, and s7 had 34 of them wrong.** One false alarm, and that answer stayed right.
  - A condition left out: 26 parts.
  - The wrong size: 10 parts ("each year" with 1 row, "the top 5" with 4).
  - A tie: 1.
- **The retry fixed 15 of the 34.** The model, told which words code's SQL ignored, wrote the filter: `state_code IS NULL`, `company_response = 'In progress'`, `date_sent < date_received`. 25 retries were kept, and 9 first results stayed with a caveat.
- **The other 19 stayed wrong.** The retry passed the checks but was still wrong (10); the retry looked wrong again or failed, so the first result stayed with a caveat (8); or only a tie was flagged (1). The model can't always write the condition the warning names: masked ZIP codes, census regions, "closed with explanation but not on time".
- **The 115 questions with no warning got s7's answers**: no verdict changed, and only one plan reply differed.
- **Cost:** 2,411 tokens read per question (s7: 1,510), for the retries; a median of 15.1 seconds per question (s7: 13.0). The run took 55 minutes.

The hypothesis, checked:
- Some of s7's dropped conditions come back: yes. Most of the 15 wins are those.
- Some "each year" and "which one" questions come back: yes, 5 of them ("each channel", "each year", "each response", "each product", "each of the three credit bureaus").
- False alarms cost answers: no, not in this run. 1 false alarm, and it stayed right.
- What it shows: checking a result for signs that need no gold answer works, as long as the model can write the SQL it is pointed to. A warning that names the missing words is the useful part.

**A caution.** The "condition left out" check aims at the failure s6's results showed on this benchmark. Its rules (the common question words, the measure's words) were written without looking at any question, and the benchmark stayed frozen. But I knew the kind of failure to look for, which a benchmark of new questions wouldn't share.

## Hypothesis

- **Some of s7's dropped conditions come back.** The model now writes those parts, with a warning naming the words code's SQL ignored. In s6 the model kept such conditions when it wrote the part.
- **Some "each year" and "which one" questions come back**, the wrong-size cases s6 lost.
- **False alarms cost answers.** A harmless word the check doesn't know sends a right answer from code to the model, and the model's retry is kept whenever it passes. That can lose questions s7 got right.
- **What it costs:** one more LLM call per suspicious part.

Expected: a small gain on the messy-data questions, within noise.

## What the LLM sees

The plan prompt is s6's. A part sent back gets s7's prompt for that part's question, plus the warning at the end:

```text
-- A first answer to this question looked wrong: The question also says "no state recorded", but the SQL counts every complaint, with no filter for it. Write SQL that answers the whole question, with every condition it states.
```

Print a question's parts with their checks: `uv run python -m architecture.s8_result_checks.context --dataset sample "How many complaints came in each year?"`.

## Points to review

- **19 flagged questions stayed wrong.** Their warnings named the right words, but the model's retry missed the condition. A second retry, or examples of such filters (s9), could help.
- **The tie check flags trivial ties**, for example companies with 1 complaint each at the bottom of a "least" list. Ties could be ignored below a size.
- **The list of common question words is mine (Claude's)**, written from general English, never from benchmark questions. A word missing from it is a false alarm. A word wrongly on it hides a condition.
- **"Condition left out" reads only code's SQL.** A model-written result isn't checked for it, so a retry passes as long as it has rows of the right number.

## Tweaks

| Change (the `--note`) | Why | Effect |
|---|---|---|
| first version: no rows, wrong size, ties and a condition left out; the model retries once, then a caveat | s6 and s7 lost most questions to code's SQL leaving out a condition | 48.7%, +10.0 points from s7 (15 won, 0 lost, beyond noise); messy data 39% → 53% |

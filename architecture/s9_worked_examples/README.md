# s9: Worked examples

*Author: Mrunal Shah · Builds on: [s8](../s8_result_checks/) · Tables: s5's (`s5_ready_tables`) · Shared prompt for the parts the model writes · Pipeline: `repair: 1`, `plan: true`, `checks: true`*

## Idea

From s6 on, the small model doesn't write SQL first. It fills in a form for each part of the question, and code writes the SQL. The form has 16 fields. The model has only read their descriptions. A filled-in example shows it more than a description: how a "which bank" question gets `top: 1`, how "each year" becomes `by: year`, how a second part points back to the first.

s9 puts **8 worked examples in the plan prompt**, just before the question (decided 2026-12-06):
- **Where:** the plan prompt only. The prompts for the parts the model writes stay s8's.
- **How many:** 8.
- **What they cover:** every field of the form at least once. That means each kind code writes, a product, a company, a state, an issue, a consumer group, a channel, a response, timeliness, a metric, a grouping, both ends with a number, a part that uses an earlier part's answer, a reason for a part the data can't answer, and a guessed word.

Each example is a made-up question and the plan for it, as JSON with only the fields that aren't empty. They are written for the purpose, never taken from the benchmark:
- the tests check that no example shares more than 40% of its words with any benchmark question;
- code writes SQL from each plan, and it runs and returns rows on the data.

Everything else is s8's: name matching, code's SQL, the checks and their retry.

## How it answers

What s9 adds to [s8](../s8_result_checks/) is in yellow.

```mermaid
flowchart TB
    Q(["question"]) --> PLAN["LLM plans the parts · s6"]
    EX["8 worked examples:<br/>a question and its plan"]:::added --> PLAN
    PLAN --> READ["check the form · s6<br/>match names · s7"]
    READ -->|"code can write it"| CODE["code writes SQL · s6"]
    READ -->|"it can't"| S5["the model writes SQL · s5, s3"]
    CODE --> RUN["run SQL"]
    S5 --> RUN
    RUN --> CHECK["check the result · s8"]
    CHECK -->|"looks right"| BUILD["build the answer · s6"]
    CHECK -->|"suspicious"| RETRY["the model tries once more · s8"]
    RETRY --> BUILD
    BUILD --> A(["answer"])
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
```

## Results

One run on the 150 questions (full data, llama3.2, run `20261206T200940Z`, [results/REPORT.md](../../results/REPORT.md)):

- **55.3%, 6.7 points above s8.** It won 19 questions and lost 9: within noise (a chance of luck of 8.7%). It's the best score of any step.
  - **Real users: 54%, up from 40%.** 11 won, 4 lost. The largest real-user gain since s6.
  - **Messy data: 56%, up from 53%.** 8 won, 5 lost.
- **q137, the original question, is answered right for the first time.** The plan now has its three parts as the form's own kinds: the most serious issues, the worst companies, the safest companies. s8 planned them as three plain lists.
- **The plans fill in the form more cleanly.** Every plan reply changed. Most of the 19 wins are a field put right:
  - fewer stray fields: an issue was filled in 37 parts, down from 82 (s8 put "money back", "Mortgage" or "servicemember" there);
  - the right kind: rankings of companies leave the number empty, so code uses the approved 3 (11 of 15 parts, s8: 3). s8 asked for 10 in q135 and q148;
  - the right measure or grouping: a count of complaints, not of companies (q123); the top issues, not companies (q118); the money-back rate (q112).
- **One example taught a meaning too widely.** The example "slow answers" → answered late made the planner read "still in progress" as late in 4 questions that say nothing about time. 3 of them were lost (q006, q016, q100).
- **Other losses:** "each year" planned as one count (q119), a product put in the issue field and dropped (q080), and a second part that points back to the first, which then went to the model and came back wrong (q146).
- **The values the examples use were not copied.** Only once did a plan carry one the question doesn't say (the channel "Phone", q086), and that answer stayed right.
- **More parts out of scope:** 9 parts, s8 none. Some are right ("are they going up?" needs no SQL), some aren't.
- **Cost:** 3,923 tokens read per question (s8: 2,411); a median of 17.4 seconds per question (s8: 15.2). The run took 57 minutes.

The hypothesis, checked:
- Some plans get the form right where s8's got it wrong: yes, most of the wins.
- The examples can leak into plans: not as values, as feared, but as a meaning. "Slow answers" → late spread to "still in progress" and cost 3 questions.
- The longer prompt can hurt: not overall. The prompt grew by three quarters, and the plans got better.
- The order effect is larger than usual: yes, every plan reply changed. 28 questions flipped.
- Expected within noise: it is within noise, though it's the largest gain on the real-user questions since s6.

## Hypothesis

- **Some plans get the form right where s8's got it wrong:** `top: 1` for "which company", `by` for "each year", `uses_part` for "that company", `out_of_scope` with a reason. More parts then go to code instead of the model.
- **The examples can leak into plans.** A 3B model may copy an example's values, such as Ohio, Mortgage or Discover, into a question that doesn't name them. Code drops a product, company or state the question doesn't say (s6), so most such copies should do no harm.
- **The longer prompt can hurt.** The examples add about 900 tokens to the plan prompt, which grows by about three quarters. A small model can follow a long prompt less well.
- **The order effect is larger than usual.** Every plan prompt changes, so every plan reply can change, not only the ones the examples are meant to help. Some questions will flip both ways by chance.
- **What it costs:** about 900 more tokens read per question, with no extra LLM call.

Expected: within noise. The 77 questions s8 got wrong fail mostly in code's SQL (61) and in the model's retry, not in the plan's form, so examples of the form can fix only some of them.

## What the LLM sees

s6's plan prompt, with the examples between the approved words and the question:

```text
Approved words (code knows their meaning, leave them in the question): ...

Worked examples. They are made up, to show how to fill in the form. Fields not shown are "" or 0, and order is "most" unless shown.

Example question: Which money transfer firm had the most faxed complaints, and how many of its faxed ones are still open?
Its plan: {"parts": [{"question": "Which money transfer firm had the most faxed complaints?", "kind": "breakdown", "product": "Money transfer, virtual currency, or money service", "channel": "Fax", "by": "company", "top": 1}, {"question": "How many of that firm's faxed money transfer complaints are still open?", "kind": "count", "product": "Money transfer, virtual currency, or money service", "channel": "Fax", "uses_part": 1}], "guessed_words": []}

... (8 in all)

Question: <the user's question>
```

All 8 are in [context.py](context.py) (`EXAMPLES`). Print a question's parts with their checks: `uv run python -m architecture.s9_worked_examples.context --dataset sample "Which lender is safest?"`.

## Points to review

- **"Slow answers" → late was too loose.** A guessed word in an example teaches its meaning too. An example whose guess names a filter more narrowly ("not answered on time") or a worked "still open" example could stop the spread.
- **Rankings default to 3 now**, as terms.yaml says. Where a question asks for a number, the planner still has to fill it in.
- **The examples are mine (Claude's).** A first draft had 2 examples too close to benchmark questions (q043 and q121: the same shape and topic), found by the overlap test. I changed their topics and the wording of a third. I looked at those 4 benchmark questions to see why they matched, and at nothing else in the benchmark.
- **The overlap test counts shared words**, ignoring common ones. It can't see two questions that ask the same thing in different words.

## Tweaks

| Change (the `--note`) | Why | Effect |
|---|---|---|
| first version: 8 worked examples in the plan prompt, covering every field of the form | the small model often filled the form's fields wrongly: stray issues, the wrong kind, measure or number | 55.3%, +6.7 points from s8 (19 won, 9 lost, within noise); real users 40% → 54% |

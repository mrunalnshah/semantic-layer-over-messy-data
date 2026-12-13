# s6: Question plan

*Author: Mrunal Shah · Builds on: [s5](../s5_ready_tables/) · Tables: s5's (`s5_ready_tables`) · Shared prompt for the parts the model writes · Pipeline: `repair: 1`, `plan: true`*

## Idea

In s5, the meanings and the hard SQL were in place and correct, but the 3B model still put the query together wrong: missing joins, wrong aliases, extra rows. s6 takes the SQL away from the model where it can.

- **The model plans, code writes the SQL.** One LLM call splits the question into standalone parts and fills in a small form for each, as JSON: the kind of answer (a count, a share, a breakdown, the worst or safest companies, the most serious issues), the product, company, state, the measure, how to group, and how many. Code then writes each part's SQL on s5's ready tables.
- **The defined words still come from code.** Each part's question is searched for them, as in s4 and s5. Their approved meaning wins over the form: "last year" becomes `f.in_last_year`, "the safest" reads `company_severity`.
- **Code checks the form.** A 3B model fills in fields the question leaves empty, or puts a value in the wrong field ("Texas" as a company). So a name the part's question doesn't say is dropped, and a name it says must be in the data. A ranking of companies the question words in its own way ("the worst") is ranked the approved way and labeled as a guess.
- **A part code can't write goes s5's way:** a company name the data doesn't hold as written (matching names is s7's job), a kind of question the form has no shape for, or SQL that fails. The model writes that part's SQL with s5's prompt, with one repair.
- **Plan extras:** a later part can use an earlier part's company ("how often did *it* give money back?"). A part the data can't answer ("why?") gets a one-line reason. Vague words with no approved meaning are listed as guesses.

The plan is a switch shared by every step (`pipeline: plan: true`, in [query/plan.py](../../query/plan.py)). s6's [context.py](context.py) owns the form and the SQL.

## How it answers

What s6 adds to [s5](../s5_ready_tables/) is in yellow. Every step's diagram: [docs/design.md](../../docs/design.md#step-by-step).

```mermaid
flowchart TB
    Q(["question"]) --> PLAN["LLM plans the parts<br/>JSON: one form per part"]:::added
    PLAN --> READ["code checks each form<br/>drops names the part doesn't say,<br/>finds the defined words · s4"]:::added
    READ -->|"out of scope"| WHY["its one-line reason"]:::added
    READ -->|"code can write it"| CODE["code writes SQL<br/>on s5's ready tables"]:::added
    READ -->|"it can't"| S5["s5's way: context,<br/>LLM writes SQL, repair"]
    CODE --> RUN["check and run SQL"]
    RUN -->|"fails"| S5
    RUN --> BUILD["build the answer<br/>one result per part, reasons, guesses"]:::added
    S5 --> BUILD
    WHY --> BUILD
    RUN -.->|"a later part needs this part's company"| CODE
    BUILD --> A(["answer"])
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
```

## Results

One run on the 150 questions (full data, llama3.2, run `20261206T153424Z`, [results/REPORT.md](../../results/REPORT.md)):

- **37.3%, 2.0 points below s5.** It won 22 questions and lost 25, so the change is within noise. But the two question sets moved in opposite directions:
  - **Real users: 30%, up from 10%.** 13 won, 3 lost. Time words, crypto, "serious", the safest companies and the big banks now work.
  - **Messy data: 41%, down from 54%.** 9 won, 22 lost, nearly all simple one-part questions.
- **Severity and ranking: 6 of 19**, after 0 in s4 and s5. Questions that need a definition: 14 of 48 (s5: 5).
- **Several parts: 3 of 13** (s5: 1), and 10 of their 27 parts right (s5: 4).
- **Code wrote 134 of the 188 planned parts' SQL**, and none of it failed to run. 54 parts went to the model, 44 of them because a company or issue name wasn't in the data as written. Valid SQL rose from 76% to 95%; unknown columns fell from 21 to 3.
- **Code writes only what the form holds.** 21 of the 22 wins came from code's SQL. The 25 losses:
  - **A condition the form couldn't hold, or the planner didn't fill in (9):** "no state recorded", "sent on the same day", "both older Americans and servicemembers", "not on time", a date range in days, "the West Coast". Code wrote the count without it, so it counted every complaint. 13 failed answers in all came from code SQL with no filter.
  - **"Each" with no grouping (6):** "per channel", "each year", "each of the three credit bureaus": the planner left `by` empty, so one total came back.
  - **A grouping nobody asked for (4):** the planner listed per company or per year for a question that wants one number.
  - **Other (6):** a month as a date, not a number; a count read as a ranking; two counts the benchmark wants in one row; the model's SQL for parts code couldn't write.
- **The planner split 19 one-part questions into several parts.** The benchmark matches each, so that alone costs nothing.
- **The guessed words are mostly noise:** 74 questions got at least one, such as "on time", "received" and "state".
- **Cost:** 2,849 tokens read per question (s5: 4,657), since most parts skip s5's long prompt. But a median of 16.1 seconds per question (s5: 12.1), for the extra plan call. The run took 55 minutes.

The hypothesis, checked:
- One-part questions should gain the most: no. 58 → 53. The real-user ones gained, but the messy-data ones lost when the form missed a condition.
- Ranking and severity questions should work: yes, in part. 0 → 6 of 19.
- Several-part questions should gain: yes. 1 → 3 questions, 4 → 10 parts.
- Some will be lost: yes, 25. More than expected, and mostly on questions s5 already got right.
- What it shows: code's SQL is right when the form holds the whole question, which is what the real users ask (time words, products, severity). Where the question has a condition the form has no field for, code answers a simpler question without saying so. A check that the form covers the question (see below) would send those to the model.

## Hypothesis

- **One-part questions should gain the most.** s5 lost many of them on joins, aliases and row counts. Code's SQL has none of those mistakes, so what's left is the plan: the right kind, product and filters.
- **Ranking and severity questions should finally work.** They were 0 of 19 in s4 and s5. Code reads `company_severity` and `serious_issues` with exactly the columns and rows the definitions ask for.
- **Several-part questions should gain.** s5 got 1 of 13. Each part now gets its own result, and the benchmark matches each one.
- **Some will be lost.** The planner can pick the wrong kind or product, split a question badly, or leave out a filter. Questions code has no shape for (a list of complaints, two companies compared by name) still go to the model, now with a part's question instead of the whole one.
- **What it costs:** one more LLM call per question (the plan, about 1,200 tokens read), and fewer SQL calls, since code writes most parts.

Expected: the largest gain of any step, toward 45–55%.

## What the LLM sees

The plan prompt: the task, the form's fields, the products (11 on the full data), the 15 metrics with their descriptions, the approved words, then the question. Ollama holds the reply to a JSON schema whose product, measure and grouping fields can only take values from the data. Print a plan, the checked form and each part's SQL with `uv run python -m architecture.s6_question_plan.context --dataset sample "Which bank is safest, and why?"`. The prompt's start:

```text
You plan how to answer a question about the CFPB Consumer Complaint Database: ... You don't write SQL: code does, from your plan.

Split the question into its parts, in order. Each part is one thing the user wants to know, written as a complete question of its own ...
```

A part that goes s5's way gets s5's prompt for that part's own question.

## Points to review

- **Code answers a simpler question without saying so.** When the form can't hold a condition ("no state recorded", "same day"), code's SQL leaves it out. A coverage check would catch most of these: a part whose form is a plain count with no filter, while its question says more than "how many complaints", goes to the model. Not tried, since each step runs once.
- **"Each" and "per" should set the grouping.** The planner often leaves `by` empty for "each year" or "per channel". Code could set it from those words, as it already drops a grouping the question doesn't name for counts and shares. It doesn't check breakdowns, where 4 unwanted groupings came from.
- **Build s7 on s6 or on s5?** s6 is 2 points lower overall, within noise, but it triples the real-user score (10% → 30%), which the deck and report are about. To decide before s7.
- **The guessed words need a filter.** Most guesses are ordinary words ("received", "state"). Only a word that changes the answer should be flagged.
- **The planner fills in fields the question leaves empty.** On made-up questions it put a product into the company and issue fields, "Texas" into the company field, and a product into parts that named none. Code drops each name the part's question doesn't say, which also drops a name the planner left out of a reworded part.
- **"The most serious complaints" is a defined phrase.** So "Which company had the most serious complaints?" reads `serious_issues` (the kinds of complaint), as terms.yaml defines it, not a ranking of companies. The approved meaning wins over the plan, as in s4 and s5.
- **A ranking in other words** ("the worst") isn't an approved word. s6 ranks it the approved way and labels it as a guess, since the plan says it is a ranking.
- **Company names must match the data as written** ("WELLS FARGO & COMPANY", not "Wells Fargo"). Until s7 matches names, such a part goes to the model.
- **"Is A or B worse?"** names two companies, which the form can't hold, so it goes to the model.
- **The planner's own wording counts.** Each part is the planner's rewording, so a part can lose the user's year or product. The checks read each part's own question.
- **The plan's guesses aren't scored yet.** The benchmark has no gold for them; they are shown in the answer and recorded in the run file.

## Tweaks

| Change (the `--note`) | Why | Effect |
|---|---|---|
| first version: the LLM plans the parts, code writes their SQL on s5's tables | the model's SQL around the ready tables failed on joins, aliases and row counts | 37.3%, −2.0 points from s5 (22 won, 25 lost, within noise); real users 10% → 30% |

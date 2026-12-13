# Plan: s4 to s9, then the deck and the report

> Decided by Mrunal on 2026-12-05. Due **Tuesday, December 8, 2026**. What each step does and why is in [design.md](design.md); this page is the order of work, the rules, and where each result lands.

## What we deliver

By December 8:
1. **The finished architecture:** ten steps, s0 to s9. Each step adds one component, and each is run once on the same 150 questions.
2. **A slide deck** of up to 10 slides, to present.
3. **A written report** of up to 10 pages.

The deck and the report tell the same story, in simple words with little text: the problem, the architecture built step by step, and what each step changed, shown in charts. Both are shareable Claude pages (Slides and Docs) that download as PowerPoint, Word or PDF.

Both follow the original question through every step:
> "What are the most serious complaints, which companies have them, and which companies are safe?" (q137)

## The rules

- **One run per step.** Each step is run once on the benchmark, when it is built. Earlier steps aren't run again, and there is no final run of all ten. This replaces the old rule that every architecture is rerun when shared code changes.
  - New pipeline steps are off by default, so they don't change how earlier steps answer.
  - The report notes that earlier runs used older shared code. The deck and the report say why the comparison still holds.
  - The quick code checks (pytest, about 2 minutes) still run after each change. They catch breakage; they don't score anything.
- **The benchmark is frozen as drafted** (2026-12-05): 150 questions, 164 frozen answers, the draft definitions. A later change would split the results into groups that can't be compared. Review comments from Mark therefore become notes for the report's limits and future work, not changes to the answers.
- **Each step in its simplest version.** Three days leave no room for extra tweaks. Embeddings for issue wording (part of s7's design) become future work, so no model download is needed.
- **Accuracy decides; the noise check qualifies it.** The report compares each step with the step it builds on: the questions it won and lost, and McNemar's exact test. A step that loses accuracy is still recorded, and the next step builds on the best step so far.
- **Ollama stays at 0.40.21** until the last run. An update changes replies, so decline one if Ollama offers it.

## How many iterations

**Seven iterations, ten runs, about 5 hours of runs in all.**

| # | Iteration | What it adds | Runs | Run time |
|---|---|---|---|---|
| 0 | s0–s3 on the new benchmark | Nothing new. After s2's "random sample" sentence is fixed, this is their one run on the 150 questions | s0, s1, s2, s3 | about 75 min |
| 1 | s4 definitions | the approved meanings of vague words, looked up by code | s4 | about 30 min (took 58) |
| 2 | s5 ready tables | dbt tables for the hard words, so the SQL stays short | s5 | about 30 min (took 55) |
| 3 | s6 question plan | the question split into parts; code builds the answer | s6 | about 40 min (took 55) |
| 4 | s7 name matching | nicknames and fuzzy matching for company and product names (the RAG step) | s7 | about 40 min (took 44) |
| 5 | s8 result checks | empty results, ties and odd sizes caught: retry once, then a caveat | s8 | about 45 min (took 55) |
| 6 | s9 worked examples | a few fixed examples in the prompt | s9 | about 50 min (took 57) |

The run times start from the 2026-12-05 runs, where s0 to s3 took 5 to 11 seconds a question, and grow with each step's prompt. From s6 on, each question also costs an LLM call for the plan.

## Every iteration, the same tasks

1. **Build** the step: copy `architecture/_template/`, set `builds_on:` to the step before, and write its code. A pipeline step is written once in `query/` and switched on in `architecture.yaml`.
2. **Test** the code: unit tests for the new part, then the quick checks on the sample.
3. **Run** it once on the 150 questions: `uv run python eval/run.py -a <step> --note "<what it adds>"`.
4. **Read** the result in [results/REPORT.md](../results/REPORT.md): accuracy, won and lost against the step before, the noise check, the failure types, and the step's own metric ([design.md](design.md#component-metrics-planned-with-their-steps)).
5. **Write it up:** the step's README ("How it answers" and "Results"), the status table in design.md, and context.md.
6. **Commit** on `feature/insight-architecture`, after Mrunal's OK.

Iteration 0 also includes:
- fixing s2's sentence to "The database holds every complaint received since December 2011." This sentence is in s1's semantic layer, so s1's tables are rebuilt once before the run.
- rewording the report's warning about older shared code so it fits the one-run rule.

## The six steps: what is decided

| Step | Decided (2026-12-05) | Its own metric |
|---|---|---|
| s4 definitions | Code looks up only the words that have a definition: the 18 terms in `definitions/terms.yaml` and the severity table. A vague word with no definition is caught by s6's plan. | terms found, against each question's `needs` |
| s5 ready tables | The tables are chosen from the definitions, never from benchmark questions. | accuracy on judgment questions; SQL length |
| s6 question plan | One LLM call with JSON output lists the parts in order, each in or out of scope, plus the question's vague words. A vague word with no definition gets a labeled guess and goes on a review list. | the right number of parts; each part answered |
| s7 name matching | The nickname list is `architecture/s7_name_matching/aliases.csv`. It is written for the largest companies by complaint count, never from benchmark questions. Fuzzy matching uses DuckDB's `jaro_winkler_similarity`, only for the names the plan lists. No embeddings. | names matched, against the names in the gold SQL |
| s8 result checks | A suspicious result goes back to the LLM once with the warning, like repair. If it still looks wrong, the answer carries a caveat. | wrong answers caught, against false alarms |
| s9 worked examples | A few questions written for the purpose, each with SQL checked against the data. Never benchmark questions. | the gain, against the extra tokens |

Still decided when the step is built: s7's fuzzy cut-off and how many names go into the prompt, and how s4 and s5 bridge the severity table's raw issue names to s1's current ones.

## Schedule

| Day | Work |
|---|---|
| Sat Dec 5 | Iteration 0: fix the sentence, then run s0–s3 (about 75 min). Build s4 while it runs, then run s4. |
| Sun Dec 6 | Iterations 2 and 3: s5, then s6, the largest step. |
| Mon Dec 7 | Iterations 4, 5 and 6: s7, s8, s9. Gather the chart data and start the deck and the report with the results so far. |
| Tue Dec 8 | Finish the deck and the report with s9's results, then read them through. Due. |

If a step runs late, the next one starts anyway: every step gets built, and each gets its one run.

## Where the results are

- **After every run:** [results/REPORT.md](../results/REPORT.md) is regenerated. It holds the leaderboard, each step against the step it builds on, accuracy by question set, failure types and cost. Every question's SQL, reply and verdict are in that run's file in `results/runs/`.
- **For each step:** the "Results" section of its README, and the status table in [design.md](design.md#the-steps-at-a-glance).
- **The original question:** each step's answer to q137 is in its run file. The deck and the report show them side by side.
- **At the end:** the links to the deck and the report go into the README and context.md.

## The deck and the report

The style: simple words, little text, one idea per slide, and charts rather than tables.

**Mrunal's requests for the deck (2026-12-06):**
- **Visually beautiful, in the spirit of Kurzgesagt's "In a Nutshell" style:** flat, bright illustrations on a dark background, bold rounded shapes, few words. The style is the inspiration; no Kurzgesagt characters, logos or artwork.
- **The architecture built step by step, with accuracy rising beside it:** one view where each step adds its piece to the diagram, and a chart on the side shows the score so far.
- **One page for the fixes:** every fix made while building the architecture (for example, the reply-length cap, the name grounding, the typo rule instead of Jaro-Winkler), to show the work. Shown scattered across the page, or another layout. Claude shows Mrunal the layout options before building it.
- **One page for the small and the bigger model, side by side**, on the final architecture.
- No dense text. The other pages are Claude's choice.

**A bigger model, once s9 is done:** the final architecture also runs on the 150 questions with a bigger model, to show whether the limit is the model or the design. Which model, and its download, need Mrunal's OK first.

The deck, up to 10 slides (to be redrawn around the requests above):
1. The question: q137, and why it is hard to answer.
2. The data: 19 million messy complaints, with renamed categories, text columns and vague words.
3. The approach: one component per step, each measured on 150 questions.
4. The architecture, end to end.
5. Steps s0–s3: the foundation.
6. Steps s4–s9: the components for insight questions.
7. Results: accuracy, step by step.
8. What each step fixed: failure types per step.
9. The original question, as the first and the last step answer it.
10. What we learned, the limits, and what comes next.

The report follows the same order with more detail: how the benchmark is built and scored, a short section per step, the noise check, cost, and the limits (draft definitions, one run per step, one small model, and the order effect: a reply can depend on the question asked before it).

The charts, all from the run files:
- accuracy per step, for both question sets;
- questions won and lost against the step before;
- failure types per step;
- accuracy against seconds per question;
- questions that need a definition, against those that don't.

## Risks

| Risk | What we do |
|---|---|
| s6 takes more than a day | build its simplest form first; the answer it builds can stay plain |
| Ollama updates itself | decline the update; the report warns when compared runs used different versions |
| a step loses accuracy | record it; the next step builds on the best step so far |
| the review finds an error in the benchmark | note it in the report's limits; the answers stay frozen |
| a reply never ends | every reply stops at 2,048 tokens (added 2026-12-05, after s4's first try hung for 90 minutes) |

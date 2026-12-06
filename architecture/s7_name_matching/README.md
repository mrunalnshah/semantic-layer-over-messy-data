# s7: Name matching

*Author: Mrunal Shah · Builds on: [s6](../s6_question_plan/) · Tables: s5's (`s5_ready_tables`) · Shared prompt for the parts the model writes · Pipeline: `repair: 1`, `plan: true`*

## Idea

Users write "Wells Fargo" or "BofA". The data says 'WELLS FARGO & COMPANY' and 'BANK OF AMERICA, NATIONAL ASSOCIATION'. In s6, code used a company or issue only if the data held it exactly as written, so 44 parts in 39 questions went to the model instead. s7 matches those names to the data's own names: the RAG step, with a lookup instead of a vector search.

- **Companies**, in this order:
  1. a short name from [aliases.csv](aliases.csv) ("BofA", "Chase", "Amex"), written for the 50 largest companies by complaint count, never from benchmark questions;
  2. the same name once both lose their punctuation and legal endings ("Wells Fargo" = "WELLS FARGO & COMPANY");
  3. the first words of a name ("Navient" = "Navient Solutions, LLC.");
  4. a typo: a word of 5 letters or more may be one letter off ("Wells Frago").

  Several names fit: the one with the most complaints. Nothing fits: the same steps again without ordinary words at the end ("Wells Fargo Bank").
- **Issues:** the issue that shares at least two thirds of the words ("charged fees" = "Charged upfront or unexpected fees"), among the issues filed about the part's product.
- **The answer says what was matched**, for example: "BofA" read as the company BANK OF AMERICA, NATIONAL ASSOCIATION (by a short name).
- **No match:** a company still sends the part to the model. Issue words are left out, and the answer says so. A "name" made only of ordinary words ("mortgage lenders") isn't a name, and is dropped.
- **The parts the model writes** get the real name of any short name in their question, in the prompt.

The typo step replaces the planned `jaro_winkler_similarity`. Jaro-Winkler can't tell a typo from another company: "Acme Lending" scores 0.98 against "Ace Lending", as high as "Wells Frago" against "Wells Fargo". Issue wording by embeddings stays future work.

## How it answers

What s7 adds to [s6](../s6_question_plan/) is in yellow.

```mermaid
flowchart TB
    Q(["question"]) --> PLAN["LLM plans the parts · s6"]
    PLAN --> READ["code checks each form · s6"]
    READ -->|"a company or issue<br/>not in the data as written"| MATCH["match the name<br/>short names, legal endings off,<br/>first words, typos; issue words"]:::added
    NAMES[("aliases.csv<br/>+ the data's names<br/>and complaint counts")]:::added -.-> MATCH
    MATCH -->|"matched"| CODE["code writes SQL · s6"]
    READ -->|"names found"| CODE
    MATCH -->|"no company"| S5["s5's way: context + real names<br/>of short names, LLM writes SQL"]:::added
    CODE --> RUN["check and run SQL"] --> BUILD["build the answer<br/>+ which names were matched"]:::added
    S5 --> BUILD
    BUILD --> A(["answer"])
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
```

## Results

One run on the 150 questions (full data, llama3.2, run `20261206T165647Z`, [results/REPORT.md](../../results/REPORT.md)):

- **38.7%, 1.3 points above s6.** It won 10 questions and lost 8, so the change is within noise.
  - **Real users: 38%, up from 30%.** 5 won, 1 lost.
  - **Messy data: 39%, down from 41%.** 5 won, 7 lost.
- **Company matching worked: 5 won, none lost.** "Wells Fargo", "Chase" (twice), "PayPal" and "Coinbase" now reach code's SQL with the data's name. 14 companies were matched in all, 13 by a short name. Only 2 company names were left for the model.
- **Issue words cut both ways: 4 won, 7 lost.**
  - The planner often puts something that isn't an issue into the issue field: a consumer group ("older_american"), a product ("checking accounts"), a response ("monetary relief", "in progress"). 16 such words matched no issue and were left out.
  - Leaving them out **won 4** questions where the word was noise, since code then wrote the SQL.
  - But it **lost 5** where the word was the question's condition ("in progress", "some form of relief", "public statement"). In s6, those parts went to the model, which kept the condition. In s7, code's SQL leaves it out: s6's failure mode again.
  - **2 wrong matches lost 2 more:** "servicemember" matched "Problem with customer service", because both words start with "servi"; and "mortgage complaints" matched the issue "Closing on a mortgage".
- **Questions with no name to match: 1 won and 1 lost**, both from the [order effect](../../docs/design.md#the-order-effect) (6 plan replies differ from s6's).
- **Code wrote 175 of the 188 parts' SQL** (s6: 134). Valid SQL rose from 95% to 98%.
- **Cost:** 1,510 tokens read per question (s6: 2,849); a median of 13.0 seconds per question (s6: 16.3). The run took 44 minutes, the fastest since s3.

The hypothesis, checked:
- The parts that went to the model for a name now get code's SQL: yes. 54 → 13 such parts.
- A wrong match is a wrong answer: yes. 2 wrong issue matches, and 5 issue words left out that were the question's condition.
- Every other question gets s6's answer, apart from the order effect: yes. 1 won and 1 lost.
- What it shows: matching company names is a clear gain. Issue words are mostly the planner's noise, and leaving them out helps only when they really are noise. The issue field should match or send the part to the model, never drop the words silently.

## Hypothesis

- **The parts that went to the model for a name now get code's SQL.** In s6, 18 company names and 26 issue words weren't in the data as written, in 39 questions. Code answered s6's other parts better than the model did (39% of questions with code-only parts, 35% with model-only parts).
- **A wrong match is a wrong answer.** Issue words often name the product or a defined word, not an issue. Some will match a narrow issue that isn't what the user meant, and dropping unmatched issue words can widen a question.
- **Every other question should get the same answer as in s6**, except for the order effect: s7's prompts differ only where a short name or a match changes them.
- **What it costs:** no LLM call. The data's names are read once per run.

Expected: a small gain, a few questions, within noise.

## What the LLM sees

The plan prompt is s6's. A part the model writes gets s5's context, plus the real names of the short names in its question:

```text
-- Company names in the question, as the data writes them:
--   "BofA" is c.company_name = 'BANK OF AMERICA, NATIONAL ASSOCIATION'
```

Print a plan with its matches: `uv run python -m architecture.s7_name_matching.context --dataset sample "How often did BofA give money back?"`.

## Points to review

- **Issue words with no match should send the part to the model, not be left out** (decided before the run). The run lost 5 questions to that, against 4 won. Not changed, since each step runs once.
- **The stem is too short.** Five letters make "servicemember" and "service" one word. A real stemmer, or a match on whole words only, would avoid it.
- **The planner's issue field holds other things:** consumer groups, products, responses. The plan prompt could say the issue field is for the issue as filed, and the other fields for the rest.
- **The short-name list is mine (Claude's), from general knowledge**, for the 50 largest companies. Some brands belong to a parent company in the data (Cash App to 'Block, Inc.', Zelle to 'Early Warning Services, LLC', Marcus and Apple Card to 'GOLDMAN SACHS BANK USA'). Mrunal and Mark should check it.
- **Issues only, not sub-issues.** s6's form has one issue field, and a sub-issue can sit under several issues.
- **The first words of a name can mislead:** "First National Bank" matches 'FIRST NATIONAL BANK OF OMAHA', the one with the most complaints of several. The answer names it, so the user can see.

## Tweaks

| Change (the `--note`) | Why | Effect |
|---|---|---|
| first version: company names matched by short names, legal endings, first words and typos; issue words by shared words | s6 sent 44 parts to the model because a name wasn't in the data as written | 38.7%, +1.3 points from s6 (10 won, 8 lost, within noise); real users 30% → 38%; company matching 5 won, 0 lost |

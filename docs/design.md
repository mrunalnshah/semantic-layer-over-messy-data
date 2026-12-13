# Design: the architecture, step by step

What the system is meant to become, how it gets there one component at a time, where RAG fits, which tools each part uses, and how every step is measured. It is written for the whole team and for anyone new to the project. How the code is built today (modules, contracts, failure handling) is in [architecture.md](architecture.md).

**The goal.** A small local LLM (Llama 3.2, 3B parameters) answers plain-English questions about the messy CFPB complaint data correctly. The questions range from simple counts ("How many complaints came from Texas?") to vague questions that ask several things at once ("What are the most serious complaints, which companies have them, and which are safe?"). Every number in an answer comes from SQL the system ran, never from the model's memory.

**The method.** The design is built one component at a time. Each **step** is a folder in [architecture/](../architecture/README.md) that adds one component to the step before it (`builds_on:` in its `architecture.yaml`). The benchmark asks every step the same 150 questions, on the same frozen data, with the same model, so the report shows what each component gained or lost ([Metrics](#metrics)).

**Reading the diagrams.** A **yellow** box is what that step adds. A **blue** cylinder is data. A plain box (Mermaid's default color) comes from an earlier step, and its label says which (for example "repair · s3"). The RAG step is **pink** in the finished design and in [where RAG is used](#where-rag-is-used).

Contents: [the finished design](#the-finished-design) · [the steps at a glance](#the-steps-at-a-glance) · [step by step](#step-by-step) · [where RAG is used](#where-rag-is-used) · [tools](#tools) · [metrics](#metrics) · [open points](#open-points)

## The finished design

This is the system once every step is built (s9):

```mermaid
flowchart TB
    Q(["question"]) --> PLAN["Plan the parts · s6<br/>one LLM call with JSON output:<br/>complete parts, in order, each in or out of scope"]
    PLAN -->|"part out of scope"| WHY["Say why, in one line · s6"]
    PLAN -->|"each part, in order"| LOOK
    subgraph PART ["For each part"]
        LOOK["Look up judgment words · s4<br/>code reads the approved definitions"] --> MATCH["Match names · s7 · RAG<br/>aliases and fuzzy matching;<br/>issue wording by embeddings, later"]
        MATCH --> CTX["Build the context<br/>clean tables s1 · semantic layer s2 · meanings s4<br/>ready tables s5 · matched names s7"]
        CTX --> LLM["Write SQL · s0<br/>Llama 3.2 3B on Ollama"]
        LLM --> RUN["Check and run · s0<br/>SQLGlot checks it, DuckDB runs it"]
        RUN -->|"can't run"| FIX["Repair once · s3<br/>the error goes back to the LLM"]
        FIX --> LLM
        RUN --> RES["Check the result · s8<br/>no rows, ties, odd sizes"]
    end
    RES -->|"next part; code passes on<br/>an earlier answer it needs"| LOOK
    RES --> ANS["Build the answer · s6<br/>code: a table per part, the meanings used,<br/>caveats, flagged guesses"]
    WHY --> ANS
    ANS --> A(["answer"])
    DEF[("definitions/<br/>approved meanings, severity")]:::store -.-> LOOK
    IDX[("name index in DuckDB<br/>names, aliases, issue vectors")]:::store -.-> MATCH
    DB[("DuckDB<br/>raw table, clean tables,<br/>ready tables, definitions")]:::store -.-> RUN
    class MATCH rag
    style PART fill:none,stroke:#94a3b8
    classDef store fill:#dbeafe,stroke:#1d4ed8,color:#111
    classDef rag fill:#fce7f3,stroke:#be185d,stroke-width:2px,color:#111
```

1. **Plan** (s6). One LLM call splits the question into complete, standalone parts, in order, and marks each part in or out of scope. Shared details ("in Texas") go into every part. Out of scope means "why" questions, predictions, advice, and anything that needs company size or the complaint text; such a part gets a one-line reason. Today the chat app's router makes that call for whole questions.
2. **Each part** runs the same path:
   - its judgment words get their approved meaning (s4);
   - its company, product and issue words get the real names from the data (s7, the RAG step);
   - the LLM writes one SQL query from the context;
   - code checks the query and DuckDB runs it, with one repair try if it can't run (s3);
   - code checks the result (s8).

   A part that needs an earlier part's answer (the company it found, say) gets it from code.
3. **Answer** (s6). Code, not the LLM, builds the answer from the result tables. It shows the meanings it used and CFPB's caveats, and labels any meaning that was guessed.

The LLM does four jobs: it writes SQL for each part, repairs it, plans the parts, and guesses a meaning for a word nobody has defined yet. Everything else is code, so every step can be scored on its own.

## The steps at a glance

```mermaid
flowchart TB
    subgraph BUILT ["Built and measured"]
        direction LR
        S0["s0<br/>raw schema"] --> S1["s1<br/>clean tables"] --> S2["s2<br/>semantic layer"] --> S3["s3<br/>SQL repair"] --> S4["s4<br/>definitions"] --> S5["s5<br/>ready tables"] --> S6["s6<br/>question plan"] --> S7["s7<br/>name matching · RAG"] --> S8["s8<br/>result checks"] --> S9["s9<br/>worked examples"]
    end
    subgraph PLANNED ["Built, not yet measured"]
        direction LR
        S10["s10<br/>answer check"] --> S11["s11<br/>complaint RAG · Qdrant"] --> S12["s12<br/>SQL or RAG router"]
    end
    S9 --> S10
    class S0,S1,S2,S3,S4,S5,S6,S7,S8,S9 built
    class S10,S11,S12 planned
    style BUILT fill:none,stroke:#94a3b8
    style PLANNED fill:none,stroke:#94a3b8
    classDef built fill:#dcfce7,stroke:#15803d,color:#111
    classDef planned fill:#f9fafb,stroke:#6b7280,stroke-dasharray:4 3,color:#111
```

| Step | Adds | Main tools | Measured by | Status |
|---|---|---|---|---|
| [s0](#s0-raw-schema-the-baseline) | The LLM writes SQL from the raw table's schema | Ollama, Llama 3.2 3B, SQLGlot, DuckDB | accuracy: the floor | built · 16% |
| [s1](#s1-clean-tables) | A clean star schema, built by dbt | dbt-duckdb | accuracy against s0 | built · 23% |
| [s2](#s2-semantic-layer) | What every table and column means, allowed values, 15 metrics, a glossary | dbt's YAML | accuracy against s1 | built · 34% |
| [s3](#s3-sql-repair) | SQL that can't run goes back to the LLM once, with the error | Ollama, a second chat turn | accuracy against s2; repairs that worked | built · 40% |
| [s4](#s4-definitions) | Approved meanings for judgment words, looked up by code | definitions/, DuckDB schema `definitions` | accuracy on questions that need a definition; words found | built · 40% |
| [s5](#s5-ready-tables) | Ready-made tables for the hard words | dbt-duckdb | accuracy on judgment questions; SQL length | built · 39% |
| [s6](#s6-question-plan) | The LLM plans the parts; code writes their SQL and builds the answer | Ollama JSON output | accuracy on several-part questions; parts answered; the plan | built · 37% |
| [s7](#s7-name-matching-the-rag-step) | Company, product and issue names matched to the real ones (RAG) | aliases.csv, name rules in Python; embeddings later | names matched; company and nickname questions | built · 39% |
| [s8](#s8-result-checks) | Code checks each result: no rows, ties, odd sizes | Python | wrong answers caught; false alarms | built · 49% |
| [s9](#s9-worked-examples) | A few fixed examples in the prompt | the prompt | accuracy; prompt size | built · 55% |
| [s10](#s10-answer-check) | The model checks each part's SQL and result against the question once | Ollama JSON output | accuracy against s9; verdicts, retries kept | built, not run |
| [s11](#s11-rag-over-complaint-profiles) | RAG: every complaint in SQL-written profiles in Qdrant; every part answered from them | Qdrant, nomic-embed-text on Ollama | accuracy against s10; profiles retrieved; numbers dropped | built, not run |
| [s12](#s12-router-between-sql-and-rag) | A router sends each part to SQL, to RAG, or out of scope | Ollama JSON output | accuracy against s11 and s10; the routes | built, not run |

Scores are on all 150 questions (full data, llama3.2): s0 to s3 from run `20261206T002331Z`, s4 from run `20261206T035801Z`, s5 from run `20261206T135814Z`, s6 from run `20261206T153424Z`, s7 from run `20261206T165647Z`, s8 from run `20261206T185727Z`, s9 from run `20261206T200940Z`. Each step runs once, when it is built ([plan.md](plan.md)). The order may change as results come in. A step that lowers accuracy stays in the report but isn't built on.

## Step by step

Each step's diagram shows the whole path at that step, with what it adds in yellow.

### s0: Raw schema (the baseline)

```mermaid
flowchart LR
    Q(["question"]) --> CTX["context<br/>CREATE TABLE raw_complaints"]:::added
    CTX --> LLM["LLM writes SQL<br/>Llama 3.2 3B"]:::added
    LLM --> CHK["check SQL<br/>SQLGlot"]:::added
    CHK --> RUN["run SQL<br/>DuckDB, read-only"]:::added
    RUN --> A(["answer"])
    RAW[("raw_complaints<br/>every column text")]:::store -.-> CTX
    RAW -.-> RUN
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
    classDef store fill:#dbeafe,stroke:#1d4ed8,color:#111
```

- **Adds:** the whole query path. The LLM sees one `CREATE TABLE` for `raw_complaints`: the CSV's 15 columns, all text, under their own names, and nothing else.
- **Why:** the floor. Whatever s0 answers right, the LLM manages with no help, so what a later step scores above s0 is what that step is worth.
- **Tools:** Ollama runs Llama 3.2 3B at temperature 0 with seed 42 and an 8k context. SQLGlot checks that the SQL is one read query on known tables and columns. DuckDB runs it read-only, with a 120-second limit.
- **Status:** built ([s0_raw_schema](../architecture/s0_raw_schema/)). 16% on the 150 questions: 22% on the first 100 and 4% on the real-user questions.

### s1: Clean tables

```mermaid
flowchart LR
    RAW[("raw_complaints")]:::store --> DBT["dbt build<br/>13 cleaning rules, rename seeds,<br/>55 data tests"]:::added
    DBT --> STAR[("clean star schema<br/>fct_complaints + 4 dimensions")]:::added
    Q(["question"]) --> CTX["context<br/>CREATE TABLEs: names, types, keys"]:::added
    STAR -.-> CTX
    CTX --> LLM["LLM writes SQL"] --> CHK["check SQL"] --> RUN["run SQL"] --> A(["answer"])
    STAR -.-> RUN
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
    classDef store fill:#dbeafe,stroke:#1d4ed8,color:#111
```

- **Adds:** clean data. dbt applies 13 rules: real types, blanks as NULL, states and ZIPs fixed, Yes/No as booleans, and products and issues renamed in 2017 and 2023 mapped to today's names. It then models a star schema: `fct_complaints` plus company, product, issue and location dimensions. The LLM sees the five tables' names, types and keys.
- **Why:** one wide table of text, whose categories were renamed twice, is hard to query correctly.
- **Tools:** dbt-duckdb, with 4 seeds and 55 data tests ([docs/data.md](data.md) lists every rule).
- **Status:** built by Mark ([s1_clean_tables](../architecture/s1_clean_tables/)). 23%, +7 points over s0. It won 17 questions and lost 7, within noise (a 6.4% chance of luck).

### s2: Semantic layer

```mermaid
flowchart LR
    SL["semantic layer<br/>descriptions, allowed values,<br/>15 metrics, glossary"]:::added --> CTX
    STAR[("clean star schema · s1")]:::store -.-> CTX
    Q(["question"]) --> CTX["context<br/>s1's CREATE TABLEs + their meaning"]
    CTX --> LLM["LLM writes SQL"] --> CHK["check SQL"] --> RUN["run SQL"] --> A(["answer"])
    STAR -.-> RUN
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
    classDef store fill:#dbeafe,stroke:#1d4ed8,color:#111
```

- **Adds:** the meaning of s1's tables in the prompt: what each table and column holds, every allowed value of each category column, 15 business metrics as fixed SQL, and a glossary of business terms. The tables are s1's, so s2 minus s1 is the semantic layer's value alone.
- **Why:** it stops the model from inventing names and formulas. The prompt grows to about 2,500 tokens, well inside the 8k window.
- **Tools:** the semantic layer is YAML inside dbt (`semantic_layer.yml`). dbt tests check that the allowed values the model is told are the ones the data holds.
- **Status:** built by Mark ([s2_semantic_layer](../architecture/s2_semantic_layer/)). 34%, +11 points over s1 (27 won, 10 lost, beyond noise). Before its run, the context's "random sample" sentence was fixed to say the database holds every complaint.

### s3: SQL repair

```mermaid
flowchart LR
    Q(["question"]) --> CTX["context · s2"] --> LLM["LLM writes SQL"] --> CHK["check SQL"] --> RUN["run SQL"] --> A(["answer"])
    CHK -->|"no SQL, won't parse,<br/>unknown table or column"| FIX["repair: the error goes back<br/>as the next turn of the chat, once"]:::added
    RUN -->|"DuckDB error, timeout"| FIX
    FIX --> LLM
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
```

- **Adds:** one repair try. When the SQL can't be used, the error goes back to the LLM as the next turn of the same chat, and it writes the SQL again. A result that runs but is wrong is never retried: only the gold answer could tell, and the system doesn't have it.
- **Why:** in s2's first run, 20 of its 45 failures were SQL that never ran.
- **Tools:** a shared pipeline switch (`repair: 1` in `architecture.yaml`), so any later step can turn it on.
- **Status:** built by Mrunal ([s3_sql_repair](../architecture/s3_sql_repair/)). 40%, +6 points over s2. 43 questions went to repair, 29 of them ran afterwards, and 9 came back right. None of s2's right answers was lost. It gets 3 of the 50 real-user questions right: 48 of them need a definition, which s4 adds.

### s4: Definitions

```mermaid
flowchart LR
    Q(["question"]) --> LOOK["look up judgment words<br/>code, not the LLM"]:::added
    DEF[("definitions/terms.yaml<br/>approved meanings")]:::store -.-> LOOK
    LOOK -->|"each word found:<br/>its meaning and SQL"| CTX["context · s2<br/>+ the meanings"]:::added
    CTX --> LLM["LLM writes SQL"] --> RUN["check and run<br/>repair · s3"] --> A(["answer"])
    DEFS[("schema definitions<br/>the severity table")]:::store -.-> RUN
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
    classDef store fill:#dbeafe,stroke:#1d4ed8,color:#111
```

- **Adds:** before the SQL is written, code looks up the question's judgment words ("serious", "safest", "last year", "the big banks") in the approved definitions, [definitions/terms.yaml](../definitions/terms.yaml) (18 terms). Each meaning goes into the prompt with SQL that applies it to s1's tables. When a word needs the severity rating, the prompt also shows that table, and the SQL may read the `definitions` schema.
  - Some words bring others, as terms.yaml defines them. "The safest" is defined through "serious", a ranking of companies needs the 500-complaint minimum, and serious complaints with no time named use the last 3 years.
  - A judgment word that nobody has defined isn't looked up here. s6's plan lists the question's vague words, so the labeled guess comes with s6 (decided 2026-12-05).
- **Why:** "serious" and "safe" have no column in the data. People decide what they mean, and the model must not invent it. 48 of the 50 real-user questions need a definition.
- **Tools:** Python for the lookup (each term's phrases, as whole words). DuckDB holds the definitions in schema `definitions`, which the pipeline loads with a fingerprint.
- **Status:** built by Mrunal ([s4_definitions](../architecture/s4_definitions/)). 40%, the same as s3: 6 won and 6 lost, within noise.
  - On the 48 questions that need a definition it got 5 right, against s3's 3. All 5 are simple, one-part questions ("last month", "crypto", "still open", "last year"). Severity and ranking questions: 0 of 19, as for s3. Several parts: 0 of 13 (s3: 1).
  - The main new failure: the SQL for a time word reads `last_day.d`, the data's last day, from a `WITH last_day` query. The model often kept `last_day.d` but dropped the `WITH` or the join it needs (9 queries). On those 48 questions, unknown columns rose from 6 to 22.
  - Before the run, the lookup found exactly the right words for 144 of the 150 questions and missed none. Each word's SQL for s1's tables keeps the same complaints as its approved SQL, except "serious" before 2018 (see open points).

### s5: Ready tables

```mermaid
flowchart LR
    STAR[("clean star schema · s1")]:::store --> DBT5["dbt build<br/>tables for the hard words"]:::added
    DEF[("definitions")]:::store --> DBT5
    DBT5 --> READY[("ready tables<br/>e.g. each complaint's severity,<br/>company shares per product")]:::added
    Q(["question"]) --> LOOK["look up words · s4"] --> CTX["context · s2, s4<br/>+ the ready tables"]
    READY -.-> CTX
    CTX --> LLM["LLM writes short SQL"] --> RUN["check and run<br/>repair · s3"] --> A(["answer"])
    READY -.-> RUN
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
    classDef store fill:#dbeafe,stroke:#1d4ed8,color:#111
```

- **Adds:** dbt tables that precompute what the hard words need. For example, each complaint with its severity tier, and each company's share of serious complaints per product over the last 3 years, with the 500-complaint minimum. The LLM then writes one short query.
- **Why:** ranking companies by serious complaints takes about 8 SQL steps: join the severity table, keep the last 3 years, apply the minimum, compute the shares, rank within each product. A 3B model can't write that reliably.
- **Tools:** dbt-duckdb, with the severity table as a source.
- **Status:** built by Mrunal ([s5_ready_tables](../architecture/s5_ready_tables/)); 39%, 0.7 points below s4: 8 won and 9 lost, within noise. The model used the ready columns and tables, and the `last_day` errors are gone, but the mistakes moved to joins, aliases and ranking queries that return extra rows; severity and ranking questions stay at 0 of 19. Decided 2026-12-06: s5 has its own dbt project and schema, with views of s1's tables (no copy); every complaint carries its severity and a yes/no column per time word, since s4's run showed the model drops the join a time word's SQL needs; two ready rankings, `company_severity` and `serious_issues`; and the definitions' SQL points to them. On the full data, every ready column and table matches terms.yaml's SQL run on the raw table.

### s6: Question plan

```mermaid
flowchart TB
    Q(["question"]) --> PLAN["plan the parts<br/>one LLM call with JSON output:<br/>complete parts, in order, each in or out of scope"]:::added
    PLAN -->|"out of scope"| WHY["one-line reason"]:::added
    PLAN -->|"in scope"| P
    subgraph EACH ["each part, in order"]
        P["part: a form the code checks"]:::added --> LOOK["look up words · s4"] --> CODE["code writes SQL<br/>on the ready tables · s5"]:::added --> RUN["check and run"]
        LOOK -->|"no shape for it"| LLM["context · s2, s5<br/>LLM writes SQL, repair · s3"] --> RUN
    end
    RUN -->|"a later part needs this answer:<br/>code puts it in"| P
    RUN --> BUILD["build the answer<br/>code: a table per part, meanings,<br/>caveats, flagged guesses"]:::added
    WHY --> BUILD
    BUILD --> A(["answer"])
    style EACH fill:none,stroke:#94a3b8
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
```

- **Adds:** one LLM call turns the question into complete, standalone parts, in order, each marked in or out of scope. The plan also lists the question's vague words: one without an approved definition gets a meaning guessed by the LLM, labeled as a guess in the answer, and goes to a review list that Mrunal and Mark approve, edit or drop. Each part runs the whole path on its own, and a part that needs an earlier part's answer gets it from code. Code builds the answer from the result tables. An LLM summary is optional, and code checks its numbers against the results.
- **Why:** users ask several things at once, parts can depend on each other or be out of scope, and small models invent numbers when they summarize.
- **A fixed plan, not an agent:** a 3B model picks the wrong tools or loops, and a fixed path can be scored step by step.
- **Tools:** Ollama's structured output (a JSON schema, as the router already uses); Python builds the answer.
- **Status:** built by Mrunal ([s6_question_plan](../architecture/s6_question_plan/)); 37%, 2.0 points below s5: 22 won and 25 lost, within noise. Real users rose from 10% to 30%, severity and ranking questions from 0 to 6 of 19, and several-part questions from 1 to 3 of 13. Messy-data questions fell from 54% to 41%: when the form has no field for a condition ("no state recorded", "the same day"), code's SQL leaves it out and counts every complaint. Code wrote 134 of the 188 parts' SQL, and valid SQL rose from 76% to 95%. From s6 on, each run file also records the plan. Decided 2026-12-06: the plan fills in a form per part (the kind of answer, product, company, state, measure, grouping, how many), and code writes the SQL on s5's ready tables for counts, shares, breakdowns, the worst and safest companies and the most serious issues. A part code can't write goes s5's way (the model writes its SQL, with repair). A later part can use an earlier part's company, an out-of-scope part gets a one-line reason, and vague words with no approved meaning are labeled as guesses. The plan is a shared switch, `pipeline: plan: true`.

| A user asks | The plan |
|---|---|
| "What is the most serious complaints, which company, which safe?" | 3 parts: which complaint types are serious; which companies have the highest share of them; which have the lowest ("safe" is reworded) |
| "In Texas, which bank has the most serious complaints and which the fewest?" | 2 parts, both limited to Texas |
| "Which company had the most serious complaints, and how often did it give money back?" | Part 2 waits for part 1's company, which code puts into it |
| "Which company is safest, and why?" | Part 1 is answered; "why" gets a one-line reason instead of an answer |
| "Which bank is the most trustworthy?" | "Trustworthy" isn't defined: a labeled guess, sent for review |

### s7: Name matching, the RAG step

```mermaid
flowchart TB
    Q(["question"]) --> PLAN["plan · s6<br/>also lists each part's company,<br/>product and issue words"]
    PLAN --> LOOK
    subgraph EACH ["each part"]
        LOOK["look up words · s4"] --> MATCH["match names: RAG<br/>aliases and fuzzy matching;<br/>issue wording by embeddings, later"]:::added
        MATCH -->|"the real names, or none"| CTX["context · s2, s5<br/>+ the matched names"]
        CTX --> LLM["LLM writes SQL"] --> RUN["check and run<br/>repair · s3"]
    end
    IDX[("name index in DuckDB<br/>company and product names, aliases,<br/>issue texts with vectors")]:::added -.-> MATCH
    RUN --> BUILD["build the answer · s6"] --> A(["answer"])
    style EACH fill:none,stroke:#94a3b8
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
```

- **Adds:** for each part, the plan lists the words that name a company, product or issue. Code matches them to the real names in the data and puts the matches into that part's prompt.
  - Company and product names use an alias list ("Chase", "BofA") and fuzzy matching.
  - Issue wording ("they charged me for a debt I don't owe") uses embeddings, later: future work after December 8 ([plan.md](plan.md)).
  - The nickname list lives in `architecture/s7_name_matching/aliases.csv`, written for the largest companies by complaint count, never from benchmark questions (decided 2026-12-05).
- **Why:** users write "BofA"; the data says 'BANK OF AMERICA, NATIONAL ASSOCIATION'. s2's lists of allowed values already cut invented names in failed SQL from 27 (s1) to 2, and matching handles the nicknames. Names are looked up only when the plan lists them, so "safe" never matches 'Safe Harbor Funding LLC'.
- **Tools:** DuckDB's `jaro_winkler_similarity` for fuzzy matching. For issue wording, an embedding model and DuckDB's cosine similarity. The name index lives in DuckDB, so there is no vector database.
- **Status:** built by Mrunal ([s7_name_matching](../architecture/s7_name_matching/)); 39%, 1.3 points above s6: 10 won and 8 lost, within noise. Real users rose from 30% to 38%. Company matching won 5 questions and lost none. Issue words won 4 and lost 7: leaving out issue words that matched nothing dropped the condition of 5 questions, and 2 issue matches were wrong. Decided 2026-12-06: it builds on s6, so a matched name goes into code's SQL; the short-name list covers the 50 largest companies; issue words match the issue sharing two thirds of them, within the part's product, and are left out when nothing matches; the best match is used and named in the answer. The typo rule (one letter off in a word of 5 letters or more) replaces `jaro_winkler_similarity`, which scores "Acme Lending" against "Ace Lending" as high as a real typo. Details: [where RAG is used](#where-rag-is-used).

### s8: Result checks

```mermaid
flowchart TB
    Q(["question"]) --> PLAN["plan · s6"] --> LOOK
    subgraph EACH ["each part"]
        LOOK["look up words · s4<br/>match names · s7"] --> CTX["context"] --> LLM["LLM writes SQL"] --> RUN["check and run<br/>repair · s3"]
        RUN --> RES["check the result<br/>no rows? ties at the cut-off?<br/>odd sizes?"]:::added
    end
    RES -->|"looks right"| BUILD["build the answer · s6"]
    RES -->|"suspicious"| ACT["retry once,<br/>then a caveat"]:::added
    ACT --> BUILD
    BUILD --> A(["answer"])
    style EACH fill:none,stroke:#94a3b8
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
```

- **Adds:** code checks each part's result before the answer is built. It looks for no rows (a misspelled name?), ties at the cut-off (two banks tied at 100% on time for a "top 1"), and odd sizes (a "top 3" with 1 row, a share over 100%).
- **Why:** SQL that runs can still be wrong. Only the gold answer can tell for sure, but these signs are common and need no gold.
- **Tools:** Python.
- **Status:** built by Mrunal ([s8_result_checks](../architecture/s8_result_checks/)); 49%, 10 points above s7: 15 won and none lost, beyond noise. Messy data rose from 39% to 53%. The checks fired on 35 questions, 34 of which s7 had wrong; the model's retry, told which words code's SQL ignored, fixed 15. Decided 2026-12-06: four checks (no rows, the wrong size, a tie at the cut-off, a condition code's SQL left out); a suspicious part goes to the model once more with the warning, the retry is kept if it passes, else the first result stays with a caveat; a tie only gets a caveat. A shared switch, `pipeline: checks: true`.

### s9: Worked examples

```mermaid
flowchart LR
    EX[("8 worked examples<br/>made-up questions with their plans,<br/>never benchmark questions")]:::added -.-> PLAN
    Q(["question"]) --> PLAN["plan · s6"] --> LOOK["look up words · s4<br/>match names · s7"] --> CTX["code or the model<br/>writes SQL · s6"]
    CTX --> RUN["check and run · s3<br/>check the result · s8"] --> BUILD["build the answer · s6"] --> A(["answer"])
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
```

- **Adds:** 8 fixed examples in the plan prompt: made-up questions with the plan for each, covering every field of the form (decided 2026-12-06: the plan prompt, not the SQL prompt).
- **Why:** small models copy examples well. The examples are never benchmark questions, or the benchmark would measure memory.
- **Tools:** the prompt (`prompt.txt` or the context).
- **Status:** built by Mrunal ([s9_worked_examples](../architecture/s9_worked_examples/)); 55%, 6.7 points above s8: 19 won and 9 lost, within noise (8.7%). Real users rose from 40% to 54%, and q137 is answered right for the first time. The plans fill in the form more cleanly; one example's guessed word ("slow answers" → late) spread to "still in progress" and cost 3 questions. It costs about 1,500 more tokens per question (3,923, s8: 2,411).

### s10: Answer check

- **Adds:** once a part's result is final (after s8's checks), one structured call asks the model whether the SQL and its first rows answer the whole question. A "no" with a stated problem sends the part back once with that reason; the retry is kept only if it runs and passes s8's checks, else the first result stays with a caveat. A shared switch, `pipeline: verify: true`.
- **Why:** s8's checks are rules; they can't tell a result that looks fine but answers another question.
- **Risk seen on the sample:** the 3B model judged code's right SQL for "How many complaints did Experian get in 2025?" wrong, and its retry, which added made-up filters, was kept.
- **Status:** built by Mark ([s10_answer_check](../architecture/s10_answer_check/)); not yet run on the 150 questions.

### s11: RAG over complaint profiles

```mermaid
flowchart LR
    DB[("s5's ready tables")]:::store -->|"SQL, at build time"| PROF["complaint profiles<br/>per company, company and product,<br/>product, issue, state, overview"]:::added
    PROF -->|"nomic-embed-text"| IDX[("Qdrant<br/>~20k profiles")]:::added
    Q(["question"]) --> PLAN["plan · s6, s9<br/>match names · s7"] --> RET["exact profiles for the names,<br/>then the nearest by meaning"]:::added
    IDX -.-> RET
    RET --> LLM["model answers from them<br/>code checks every number"]:::added --> A(["answer"])
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
    classDef store fill:#dbeafe,stroke:#1d4ed8,color:#111
```

- **Adds:** a Qdrant index over every complaint, and with `pipeline: rag: always` every part answered from it. The export has no complaint text, so one vector per complaint would be 19 million near-identical vectors that can't count; the index holds **profiles** instead, documents SQL wrote over every complaint of a company, a company and product (10 or more complaints), a product, an issue or a state, with counts, per year, top issues, responses, timeliness and serious complaints.
- **Retrieval is hybrid:** the exact profiles for the names the plan matched (s7) first, by payload, then vector search among the profiles about those names. The model returns an answer and a small table as JSON; code drops any row whose number isn't in the profiles shown.
- **Tools:** Qdrant in local mode (`data/qdrant/`, or a server with `QDRANT_URL`); Ollama's `nomic-embed-text` (768 dimensions). About 10 minutes to embed the full data, once per snapshot.
- **Status:** built by Mark ([s11_complaint_rag](../architecture/s11_complaint_rag/)); not yet run on the 150 questions. Expected to score below s10: it measures RAG alone.

### s12: Router between SQL and RAG

- **Adds:** with `pipeline: rag: routed`, one LLM call after the plan routes each part: "sql" (an exact count, share, list or ranking: s10's path), "rag" (describe, summarize, explain, judge: s11's profiles) or "none" (predictions, advice). Code holds the routes to the plan's scope, and an in-scope part the profiles can't answer falls back to SQL.
- **Why:** SQL is exact but only counts; RAG explains but only knows what a profile holds. Real users ask both, often in one question.
- **Status:** built by Mark ([s12_rag_router](../architecture/s12_rag_router/)); not yet run on the 150 questions.

## Where RAG is used

RAG (retrieval-augmented generation) means searching a store for the facts a question needs and adding them to the LLM's prompt. In this design it is used in **two places**: s7's name matching, for each part of a question (decided 2026-12-05, [context.md](../context.md#decisions)), and from s11 on, the complaint profiles in Qdrant that a part can be answered from ([s11](#s11-rag-over-complaint-profiles)).

```mermaid
flowchart TB
    PLAN["plan · s6<br/>lists each part's words that name<br/>a company, a product or an issue"]
    PLAN --> NAMES
    PLAN --> ISSUES
    subgraph NAMES ["company and product words, e.g. 'Chase', 'BofA'"]
        direction LR
        AL["alias list<br/>'BofA' is BANK OF AMERICA,<br/>NATIONAL ASSOCIATION"] -->|"no alias"| FZ["fuzzy matching<br/>jaro_winkler_similarity over<br/>every company and product name"]
    end
    subgraph ISSUES ["issue words, later, e.g. 'a debt I don't owe'"]
        direction LR
        EMB["embedding<br/>of the words"] --> COS["cosine similarity with<br/>the 442 Issue and Sub-issue texts"]
    end
    IDX[("name index in DuckDB<br/>names, aliases, issue texts with vectors")]:::store -.-> NAMES
    IDX -.-> ISSUES
    NAMES --> TOP["the real names: an alias, or the closest<br/>names above a cut-off; or none"]
    ISSUES --> TOP
    TOP --> CTX["added to that part's prompt<br/>as names that exist in the data"]
    class AL,FZ,EMB,COS rag
    style NAMES fill:none,stroke:#94a3b8
    style ISSUES fill:none,stroke:#94a3b8
    classDef store fill:#dbeafe,stroke:#1d4ed8,color:#111
    classDef rag fill:#fce7f3,stroke:#be185d,stroke-width:2px,color:#111
```

| What the LLM needs | How it gets it | Retrieved? |
|---|---|---|
| Real company and product names (s7) | the alias list, then fuzzy matching over every name in the data: the closest names above a cut-off, or none | **yes** |
| Real issue wording (s7, later) | the words' embedding, compared with the 442 Issue and Sub-issue texts by cosine similarity | **yes** |
| Meanings of judgment words (s4) | code looks up each term's phrases in definitions/terms.yaml | no: an exact lookup |
| Tables, columns, metrics, glossary (s1, s2) | the whole semantic layer, the same in every prompt (about 2,500 tokens, inside the 8k window) | no: no schema retrieval for now |
| Worked examples (s9) | 8 fixed examples of plans, the same for every question | no |
| Complaint profiles (s11, s12) | the exact profiles for the matched names, then vector search in Qdrant among the profiles about them | **yes** |
| Complaint text | not used: out of scope, and this export has no narratives | no |

- **Which parts go through RAG** is still open ([context.md](../context.md#open-questions), question 10). Proposed: the plan lists each part's company, product and issue words, and only those are matched. A part with none skips matching. That needs no extra LLM call, and the benchmark can score it: a part whose gold SQL names nothing should match nothing.
- **The index lives in DuckDB:** company and product names with their aliases, and the issue texts with their vectors.
- **Embeddings come last**, after December 8 ([plan.md](plan.md)). Aliases and fuzzy matching are tried first. The embedding model is chosen at s7, with two switchable backends:
  - an Ollama embedding model;
  - a sentence-transformers model, which also needs PyTorch.

  Each run records the backend it used, and each download needs Mrunal's OK.
- **Finding nothing can be right.** A part that names no company should match none, and that counts as correct.

## Tools

| Tool | Used for | Steps | Status |
|---|---|---|---|
| Python 3.12 and uv | all the code; locked dependencies | all | in use |
| DuckDB | one database file per dataset; runs every query read-only, with a time limit. From s7 it also holds the name index: fuzzy matching (`jaro_winkler_similarity`) and vector search (cosine similarity), both built in | all; s7 | in use |
| dbt (dbt-duckdb) | cleaning and the star schema (s1), ready tables (s5); data tests that check what the model is told | s1, s5 | in use |
| SQLGlot | checks the LLM's SQL before it runs: one read query, on known tables and columns | all | in use |
| Ollama with Llama 3.2 3B | writes SQL, repairs it (s3), plans the parts with JSON output and guesses undefined words (s6). Temperature 0, seed 42, 8k context; reloaded before each step in the benchmark, so replies repeat | all | in use |
| An embedding model | complaint profiles (s11, s12): Ollama's `nomic-embed-text`. Issue wording for s7 is still future work | s11, s12 | in use |
| Qdrant (qdrant-client) | the RAG index of complaint profiles: local mode in `data/qdrant/`, or a server with `QDRANT_URL` | s11, s12 | in use |
| PyYAML | reads the cases, `architecture.yaml` and `terms.yaml` | all | in use |
| pytest | smoke checks; never gated on a score | | in use |
| GitHub Actions | CI on every push: the 500-row sample with `llama3.2:1b` | | in use |
| Chainlit | the chat app | | in use |
| promptfoo (needs Node.js 20+) | optional viewer for saved runs | | in use |
| Mermaid | the diagrams in these docs (GitHub draws them) | | in use |

Not used, on purpose: no agent framework (the plan is fixed code), and no hosted tracing (Langfuse was dropped on 2026-12-05, because the run files already record every prompt, reply, SQL and verdict, in git).

## Metrics

### The score: execution accuracy

The share of questions whose result matches the frozen gold answer. A question with several parts passes only when every part does. Results are compared on their values, never on the SQL, because the same answer can be written many ways, and each step queries its own tables while the gold SQL reads the raw table. The check is lenient about presentation (column names, column order, extra columns, row order unless the question asks for one) and strict about values. A percentage never matches a fraction, decimals match to one part in a million, and NULL and NaN both mean "no value". The rules are in [eval/README.md](../eval/README.md).

### What the report shows today

[results/REPORT.md](../results/REPORT.md), regenerated after every run:

| Measure | What it tells |
|---|---|
| Accuracy, against the baseline and against the step it builds on | the headline, and what each component added |
| Won, lost and the noise check | which questions a step gained and lost against the one before, and whether the change could be luck (below) |
| Accuracy by question set | messy data (100) and real users (50); with and without a written-down definition; one part or several, and every part counted on its own |
| Accuracy by category | e.g. `renamed_category`, `company_name`, `judgment` |
| Why answers failed | one failure type per wrong answer: `no_sql`, `parse_error`, `unknown_column`, `execution_error`, `timeout`, `wrong_result`, `missing_parts`, ... |
| Valid SQL | the share of SQL that ran, right or wrong |
| Repair | questions sent to repair, those whose SQL then ran, and those that came back right |
| Cost | median seconds per question, mean tokens in and out |
| Question by question | every verdict, with the questions where steps disagree marked |

### Judging a step

Decided by Mrunal on 2026-12-05. **Accuracy decides** which step is built on. A small gain can still be luck: with 150 questions, one question is 0.7 points. So the report also compares each step with the step it builds on, question by question:
- **won**: right now and wrong before;
- **lost**: wrong now and right before;
- the **chance of luck**, from McNemar's exact test on the won and lost questions.

Under 5%, the change is **beyond noise**. Otherwise it is **within noise**: the step may still be built on, but the gain isn't claimed as progress. The same check runs on every tweak in "Tweaks over time".

On the 150 questions:

| Step | Change | Won | Lost | Chance of luck | Verdict |
|---|--:|--:|--:|--:|---|
| s1 against s0 | +6.7 pts | 17 | 7 | 6.4% | within noise |
| s2 against s1 | +11.3 pts | 27 | 10 | 0.8% | beyond noise |
| s3 against s2 | +6.0 pts | 9 | 0 | 0.4% | beyond noise |
| s4 against s3 | +0.0 pts | 6 | 6 | 100% | within noise |
| s5 against s4 | −0.7 pts | 8 | 9 | 100% | within noise |
| s6 against s5 | −2.0 pts | 22 | 25 | 77% | within noise |
| s7 against s6 | +1.3 pts | 10 | 8 | 81% | within noise |
| s8 against s7 | +10.0 pts | 15 | 0 | < 0.1% | beyond noise |
| s9 against s8 | +6.7 pts | 19 | 9 | 8.7% | within noise |

By comparison, +2 points from 5 won and 2 lost has a 45% chance of luck.

### The order effect

Measured in s4's run (2026-12-05). A reply can depend on the question asked just before it, not only on its own prompt. The likely cause: Ollama reuses its work on the previous prompt (its prompt cache), and that work comes out very slightly different when the previous prompt differs.
- s4 sends exactly s3's prompt for the 102 questions without a defined word. But the questions run in order, and from q040 on, some questions before them got a different prompt.
- Before q040, all 39 questions with s3's prompt got s3's exact SQL. After it, 22 of 58 got different SQL, and 4 verdicts flipped: 1 won, 3 lost.
- The same questions in the same order give the same answers. s4's first run, stopped at question 110 when a reply never ended, and its full run wrote the same SQL for all of the first 109 questions.

So some of a step's won and lost questions aren't caused by its change. The noise check treats them like any other flip. Starting every question from a clean state would remove the effect, but each run would take about 70 minutes longer, and s4 to s9 would be measured differently from s0 to s3. Decided on 2026-12-05: keep the method, and report the effect as a limit.

### Component metrics, planned with their steps

Accuracy says whether a step helped. A component metric says whether the component did its own job, which shows where to look when it didn't.

| Step | Component metric | Its gold |
|---|---|---|
| s4 | terms found: precision and recall of the definitions looked up, against each question's `needs` | `needs` in cases.yaml (exists) |
| s5 | accuracy on judgment questions, and how long the SQL is | |
| s6 | the plan: the right number of parts, each part answered, scope right; guesses flagged | the parts in cases.yaml (exist); out-of-scope cases (to add) |
| s7 | names matched: precision and recall against the names in each part's gold SQL; nothing matched when the gold names nothing | the names in the gold SQL (to extract) |
| s8 | wrong answers flagged (caught) against right answers flagged (false alarms) | the verdicts (exist) |
| s9 | the gain against the longer prompt's tokens and seconds | |

From s6 on, the run files also record each step's output (the parts, the matched names), so these can be scored.

**Cost** is reported, not used to decide: seconds and tokens per question today, and the number of LLM calls per question when s6 adds a call for the plan and one per part.

## Open points

Decided on 2026-12-05, for the plan to December 8 ([plan.md](plan.md)):
- **s4:** a judgment word that nobody has defined is spotted by s6's plan, which lists the question's vague words. s4 looks up only defined words.
- **s7:** the nickname list lives in `architecture/s7_name_matching/aliases.csv`. Embeddings for issue wording are future work, so no embedding model is chosen yet.
- **s8:** a suspicious result is retried once, then gets a caveat.

Still decided when each step is built:
- **s5:** the severity table is keyed by the raw Issue and Sub-issue, while s1's tables hold today's names after the renames. s4 joins it through today's names, which is exact for serious complaints from 2018 on but misses 11,002 from 2013 to 2017. s5's ready tables can join it on the names as filed, which s1's intermediate views keep.
- **s7:** the fuzzy-matching cut-off, and how many names go into the prompt.
- **s7:** which parts go through RAG ([open question 10](../context.md#open-questions)). The proposal: only the names s6's plan lists are matched.

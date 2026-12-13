# s11: RAG over complaint profiles

*Author: Mark Wagh · Builds on: [s10](../s10_answer_check/) · Tables: s5's (`s5_ready_tables`) · Pipeline: `repair: 1`, `plan: true`, `checks: true`, `verify: true`, `rag: always`*

## Idea

Up to s10, every answer is SQL. s11 tries the other way to ground a small model: retrieval. Every complaint goes into a Qdrant index, and each part of the plan is answered by the model from the documents retrieved for it. With `rag: always`, s11 measures RAG on its own; [s12](../s12_rag_router/) adds the router that picks SQL or RAG per part.

**What is indexed.** The CFPB export has no complaint text, only fields, so one vector per complaint would give 19 million near-identical vectors (about 58 GB, and some 10 hours to embed) that could never count anything. s11 indexes **profiles** instead: documents that SQL wrote over every complaint in a group, with its numbers.

| Profile | One per | On the full data | Holds |
|---|---|--:|---|
| overview | the whole data | 1 | totals, per year, top products, issues, companies, states |
| company | company | 8,239 | every complaint is in exactly one |
| company_product | company and product with at least 10 complaints | 11,763 | 99.6% of complaints; smaller pairs are in the company's profile |
| product | product | 61 | |
| issue | issue, with its sub-issues | 126 | |
| state | state or territory | 63 | |

Each one gives: complaints, first and last date, the last 12 months and 3 years, complaints per year (last 6), the five most common products, sub-products, issues (all time and in the last 12 months), companies and states, each company response with its share, timely responses, serious complaints (the approved meaning: severity tier high), and complaints from servicemembers and older Americans. Time windows count back from the data's last day, as s5's ready columns do.

## How it answers

```mermaid
flowchart TB
    Q(["question"]) --> PLAN["plan · s6, s9<br/>match names · s7"]
    PLAN --> EX["exact profiles for the names<br/>the plan matched (payload lookup)"]:::added
    EX --> VEC["nearest profiles by meaning,<br/>among those about the named things"]:::added
    VEC --> LLM["model answers from the profiles:<br/>answer, a table, sources (JSON)"]:::added
    LLM --> NUM["code checks every number<br/>against the profiles"]:::added
    NUM --> BUILD["build the answer · s6"] --> A(["answer"])
    IDX[("Qdrant: ~20k profiles<br/>nomic-embed-text vectors")]:::added -.-> EX
    IDX -.-> VEC
    DB[("s5's ready tables")]:::store -->|"SQL writes the profiles,<br/>at build time"| IDX
    classDef added fill:#fde68a,stroke:#b45309,stroke-width:2px,color:#111
    classDef store fill:#dbeafe,stroke:#1d4ed8,color:#111
```

- **Hybrid retrieval.** The plan's matched names (s7) pick the exact profiles first: the company and product, the company, the product, the issue, the state; the overview when it names nothing. Vector search fills the rest, up to 6 profiles, among the profiles about any of those names (all profiles when it names none).
- **The answer.** One structured call: `answerable`, a short answer citing profiles, a two-column table (label, value) and the sources. The table is what the benchmark scores.
- **Numbers come from SQL.** A row whose number isn't in the profiles shown is dropped, and a number in the answer that isn't in them is named in a caveat. `answerable: false` (or an unreadable reply) is an error, `rag_no_answer`; an out-of-scope part then keeps its reason.
- **Build.** `python -m pipeline -a s11_complaint_rag` writes the profiles and embeds them. The index is rebuilt when s11's `context.py`, s5's dbt project, the data or the embedding model change (recorded in `main._rag_indexes`). On the full data: about 20k profiles, around 10 minutes at the 40 documents a second measured on Ollama.
- **Tools.** Qdrant ([qdrant-client](https://pypi.org/project/qdrant-client/)) in local mode, in `data/qdrant/`; set `QDRANT_URL` to use a Qdrant server instead. Embeddings from Ollama's `nomic-embed-text` (`ollama pull nomic-embed-text`; `RAG_EMBED_MODEL` changes it). The shared code is in `query/rag.py`, behind `pipeline: rag`, off for every earlier step.

## Hypothesis

RAG alone should **lose** to s10 on the benchmark: most of its questions want an exact number for a filter the profiles don't hold (a year and a state, a sub-issue and a company), and a profile can only answer what it precomputed. It should do well on what SQL can't: "what do people complain about with X", "why", "is X any good", where s10 answers a table or says out of scope. The report shows which; s12 is the step meant to keep both.

## Tweaks

| Change (the `--note`) | Why | Effect |
|---|---|---|
| first version | | not yet run |

"""The part router (pipeline: rag: routed): sends each planned part to SQL, to RAG, or nowhere.

    "sql"   an exact number, share, list or ranking computed over the data: the SQL path
            (code's SQL on the ready tables, else the model's, with checks and verify)
    "rag"   a question answered by describing, summarizing, explaining or judging from
            evidence: "what do people complain about with X", "why", "is X any good",
            "tell me about": the complaint profiles in the RAG index (query/rag.py)
    "none"  something the data can't answer (predictions, advice, facts outside it):
            the plan's one-line reason stays

One structured LLM call per question routes all its parts at once. Code then holds the
call to the plan: a part the plan put in scope is never left unanswered ("none" becomes
"sql"), and a part the plan put out of scope can go to RAG but not to SQL ("sql" becomes
"none"), since the plan already found no SQL for it. An unreadable reply routes every
in-scope part to SQL and leaves the rest out of scope: the path the system had before.

The examples are made up, like s9's, and never benchmark questions.
"""

import json

from query import llm

SQL, RAG, NONE = "sql", "rag", "none"

PROMPT = """You route the parts of a question about US consumer complaints to the CFPB. \
Two ways can answer a part:
- "sql": a database query. For an exact number, share, average, list or ranking that is \
computed over the complaints: "how many", "what share", "which 3 companies had the most", \
"in each year", "compare the counts".
- "rag": complaint profiles, summaries of each company, product, issue and state with their \
main numbers. For a part that asks to describe, summarize, explain or judge from that \
evidence: "what do people complain about with X", "tell me about", "why do they get so many \
complaints", "is X any good", "what kind of problems".
- "none": neither can answer it: predictions, advice on what to do, or facts the complaints \
don't hold (company size, interest rates, news).

Examples (made up):
Question: How many mortgage complaints came from Ohio in 2023?
Parts: 1. How many mortgage complaints came from Ohio in 2023?
Routes: ["sql"]

Question: What do people usually complain about with Acme Bank, and how many complaints did it get last year?
Parts: 1. What do people usually complain about with Acme Bank? 2. How many complaints did Acme Bank get last year?
Routes: ["rag", "sql"]

Question: Why does Beta Lending get so many complaints, and will that change next year?
Parts: 1. Why does Beta Lending get so many complaints? (planned as out of scope) 2. Will Beta Lending's complaints change next year? (planned as out of scope)
Routes: ["rag", "none"]

Question: Which 5 companies had the most student loan complaints, and what share got monetary relief?
Parts: 1. Which 5 companies had the most student loan complaints? 2. What share of student loan complaints got monetary relief?
Routes: ["sql", "sql"]

Question: Is Gamma Credit Union a good choice for a car loan?
Parts: 1. Is Gamma Credit Union a good choice for a car loan?
Routes: ["rag"]

Now route this one, one route per part, in order.
Question: {question}
Parts: {parts}
Reply as JSON: {{"routes": ["sql" or "rag" or "none", ...]}}"""
FORMAT = {"type": "object", "required": ["routes"], "additionalProperties": False,
          "properties": {"routes": {"type": "array", "items": {"type": "string", "enum": [SQL, RAG, NONE]}}}}


def route_parts(question: str, parts: list, model: str | None = None) -> tuple[list[str], llm.Reply | None]:
    """One route per part of the plan, held to the plan's scope (see the module docstring)."""
    if not parts:
        return [], None
    listed = " ".join(f"{n}. {p.ask}" + (" (planned as out of scope)" if p.out_of_scope else "")
                      for n, p in enumerate(parts, 1))
    reply = llm.structured(PROMPT.format(question=question, parts=listed), FORMAT, model)
    try:
        said = json.loads(reply.text).get("routes") or []
    except (ValueError, AttributeError):
        said = []
    routes = []
    for n, part in enumerate(parts):
        route = said[n] if n < len(said) and said[n] in (SQL, RAG, NONE) else (NONE if part.out_of_scope else SQL)
        if part.out_of_scope and route == SQL:
            route = NONE
        if not part.out_of_scope and route == NONE:
            route = SQL
        routes.append(route)
    return routes, reply

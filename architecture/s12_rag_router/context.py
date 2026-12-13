"""s12 context: s11, with the part router (pipeline: rag: routed).

Everything the model is told, and the complaint profiles, are s11's: s12 reads s11's RAG
index (query/rag.py finds the index by the module that writes the profiles, so the two
share one Qdrant collection). The new step is shared code in query/part_router.py: after
the plan, one LLM call routes each part to "sql" (s10's path), "rag" (s11's profiles) or
"none" (out of scope, with the plan's reason). An in-scope part the profiles can't answer
falls back to SQL.

Print each part's route and how it was answered, from the project root (calls Ollama):
    uv run python -m architecture.s12_rag_router.context --dataset sample "What do people complain about with Chase, and how many complaints did it get last year?"
"""

from architecture.s11_complaint_rag import context as s11
from architecture.s1_clean_tables.context import assumptions  # noqa: F401  (a hook)

build_context = s11.build_context
validate = s11.validate
plan_parts = s11.plan_parts
part_sql = s11.part_sql
check_part = s11.check_part
documents = s11.documents  # the same profiles, so the same index as s11


if __name__ == "__main__":
    import argparse

    from architecture import load
    from pipeline import datasets
    from query.ask import ask

    parser = argparse.ArgumentParser(description="Answer a question with s12 and print each part's route.")
    parser.add_argument("question")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    args = parser.parse_args()
    answer = ask(args.question, load("s12_rag_router"), args.dataset, use_router=False)
    print(answer.text, "\n")
    print("routes:", answer.trace.plan.get("routes"))
    for n, entry in enumerate(answer.trace.parts, 1):
        how = entry.get("retrieved") if entry["source"] == "rag" else entry.get("sql") or entry.get("reason")
        print(f"{n}. {entry['ask']}\n   {entry['source']}: {how}")

"""s10 context: s9, plus a validation call before the answer (pipeline: verify: true).

Everything the model is told is s9's. The new step is shared code in query/plan.py: once a
part's result is final (after s8's checks and retry), the model gets one structured call
with the part's question, its SQL and the first rows of the result, and says whether they
answer the whole question. "No" means one more try with its reason; the retry is kept only
if it runs and passes s8's checks. One validation per part, never a loop.

Print a plan, each part's SQL, checks and verdict from the project root (calls Ollama):
    uv run python -m architecture.s10_answer_check.context --dataset sample "Which lender is safest?"
"""

from architecture.s1_clean_tables.context import assumptions  # noqa: F401  (a hook)
from architecture.s9_worked_examples import context as s9

build_context = s9.build_context
validate = s9.validate
plan_parts = s9.plan_parts
part_sql = s9.part_sql
check_part = s9.check_part


if __name__ == "__main__":
    import argparse

    from architecture import load
    from pipeline import datasets
    from query.ask import ask

    parser = argparse.ArgumentParser(description="Answer a question with s10 and print each part's verdict.")
    parser.add_argument("question")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    args = parser.parse_args()
    answer = ask(args.question, load("s10_answer_check"), args.dataset, use_router=False)
    print(answer.text, "\n")
    for n, entry in enumerate(answer.trace.parts, 1):
        print(f"{n}. {entry['ask']}\n   {entry['source']}: {entry.get('sql')}\n   checks: {entry.get('checks')}"
              f"\n   verify: {entry.get('verify')}")

"""s9 context: s8, plus worked examples in the plan prompt.

The planner (s6's one LLM call) fills in a form for each part of the question. s9 shows
it eight worked examples first: a made-up question and the plan for it, as JSON. Between
them the examples fill in every field of the form at least once (decided 2026-12-06):
each kind code writes, a product, company, state and issue, a consumer group, a channel,
a response, timeliness, a metric, a grouping, both ends with a number, a part that uses
an earlier part's answer, a reason for a part the data can't answer, and a guessed word.

The examples are written for the purpose, never taken from the benchmark (the tests
check that none is close to a benchmark question), and code writes SQL from each plan
that runs on the data. Everything else is s8's: name matching, code's SQL, the checks
and their retry.

Print a plan, each part's SQL and its checks from the project root (calls Ollama):
    uv run python -m architecture.s9_worked_examples.context --dataset sample "Which lender is safest?"
"""

import json

from architecture.s1_clean_tables.context import assumptions  # noqa: F401  (a hook)
from architecture.s7_name_matching import context as s7
from architecture.s8_result_checks import context as s8
from query.executor import Database

build_context = s8.build_context
validate = s8.validate
part_sql = s8.part_sql
check_part = s8.check_part


def _part(question: str, kind: str, **fields) -> dict:
    return {"question": question, "kind": kind, **fields}


# (question, plan). The plan shows only the fields that aren't empty: the rest are "" or
# 0, and order is "most".
EXAMPLES: list[tuple[str, dict]] = [
    ("How many Ohio mortgage complaints about trouble during payment process were filed last month?",
     {"parts": [_part("How many Ohio mortgage complaints about trouble during payment process were filed last month?",
                      "count", product="Mortgage", state="Ohio", issue="Trouble during payment process")]}),
    ("What share of Discover's credit card complaints sent by phone got a timely response?",
     {"parts": [_part("What share of Discover's credit card complaints sent by phone got a timely response?",
                      "share", product="Credit card", company="Discover", channel="Phone",
                      measure="timely_response_rate")]}),
    ("How many student loan complaints were closed with non-monetary relief each year from 2018 to 2022?",
     {"parts": [_part("How many student loan complaints were closed with non-monetary relief each year from 2018 "
                      "to 2022?", "breakdown", product="Student loan", response="Closed with non-monetary relief",
                      by="year")]}),
    ("Which bank got the most checking account complaints in Texas?",
     {"parts": [_part("Which bank got the most checking account complaints in Texas?", "breakdown",
                      product="Checking or savings account", state="Texas", by="company", top=1)]}),
    ("Which 2 products had the fewest slow answers to servicemembers?",
     {"parts": [_part("Which 2 products had the fewest slow answers to servicemembers?", "breakdown",
                      consumer="servicemember", timely="late", by="product", order="least", top=2)],
      "guessed_words": [{"word": "slow answers", "guess": "the company did not respond on time"}]}),
    ("Which payday lenders are the riskiest, and which are the safest?",
     {"parts": [_part("Which payday lenders are the riskiest?", "worst_companies",
                      product="Payday loan, title loan, personal loan, or advance loan"),
                _part("Which payday lenders are the safest?", "safest_companies",
                      product="Payday loan, title loan, personal loan, or advance loan")]}),
    ("Which money transfer firm had the most faxed complaints, and how many of its faxed ones are still open?",
     {"parts": [_part("Which money transfer firm had the most faxed complaints?", "breakdown",
                      product="Money transfer, virtual currency, or money service", channel="Fax", by="company",
                      top=1),
                _part("How many of that firm's faxed money transfer complaints are still open?", "count",
                      product="Money transfer, virtual currency, or money service", channel="Fax",
                      uses_part=1)]}),
    ("What are the most serious problems with vehicle loans, and why do lenders let them happen?",
     {"parts": [_part("What are the most serious problems with vehicle loans?", "serious_issues",
                      product="Vehicle loan or lease"),
                _part("Why do lenders let the most serious problems with vehicle loans happen?", "out_of_scope",
                      product="Vehicle loan or lease",
                      reason="The data records complaints, not why companies act as they do.")]}),
]

HEADER = ('Worked examples. They are made up, to show how to fill in the form. Fields not shown are "" or 0, '
          'and order is "most" unless shown.')


def examples_text() -> str:
    """The examples as the prompt shows them, before the question."""
    blocks = [HEADER]
    for question, plan in EXAMPLES:
        shown = {"parts": plan["parts"], "guessed_words": plan.get("guessed_words", [])}
        blocks.append(f"Example question: {question}\nIts plan: {json.dumps(shown, ensure_ascii=False)}")
    return "\n\n".join(blocks)


EXAMPLES_TEXT = examples_text()


def plan_parts(question: str, db: Database, model: str | None = None):
    """s7's plan (s6's planner, then name matching), with the worked examples in the prompt."""
    return s7.plan_parts(question, db, model, EXAMPLES_TEXT)


if __name__ == "__main__":
    import argparse

    from architecture import load
    from pipeline import datasets
    from query.ask import ask

    parser = argparse.ArgumentParser(description="Answer a question with s9 and print each part's checks.")
    parser.add_argument("question")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    args = parser.parse_args()
    answer = ask(args.question, load("s9_worked_examples"), args.dataset, use_router=False)
    print(answer.text, "\n")
    for n, entry in enumerate(answer.trace.parts, 1):
        print(f"{n}. {entry['ask']}\n   {entry['source']}: {entry.get('sql')}\n   checks: {entry.get('checks')}"
              f"\n   retry: {entry.get('retry')}\n   kept: {entry.get('kept', '-')}")

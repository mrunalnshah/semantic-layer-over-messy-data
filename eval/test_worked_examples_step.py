"""Checks for s9, the worked examples (architecture/s9_worked_examples), on the loaded
dataset with a faked planner (no Ollama):

    - s9 is s8 with the examples in the plan prompt, and nothing else;
    - without examples, s6's plan prompt is unchanged, word for word;
    - between them the examples fill in every field of the form, with values the form allows;
    - code writes SQL for each example's parts, and it runs and returns rows;
    - no example is close to a benchmark question: the benchmark is the test, so the
      examples are written for the purpose, never taken from it.
"""

import json
import re

import pytest

import architecture
from architecture.s6_question_plan import context as s6
from architecture.s9_worked_examples import context as s9
from eval import benchmark
from eval.full_data import needs_full_data
from pipeline import datasets
from query import llm, sql_checker
from query.answer_composer import Answer

DATASET = datasets.get()
S8, S9 = architecture.load("s8_result_checks"), architecture.load("s9_worked_examples")
DB = S9.database(DATASET)
VOCAB = s6.vocabulary(str(DB.path), tuple(DB.schemas))
EMPTY = {"question": "", "kind": "count", "product": "", "company": "", "state": "", "issue": "", "consumer": "",
         "channel": "", "response": "", "timely": "", "measure": "", "by": "", "order": "most", "top": 0,
         "uses_part": 0, "reason": ""}


def full_plan(plan: dict) -> dict:
    """An example's plan as the planner writes it: every field, empty unless shown."""
    return {"parts": [{**EMPTY, **p} for p in plan["parts"]], "guessed_words": plan.get("guessed_words", [])}


@pytest.fixture
def planner(monkeypatch):
    """The planner returns the given plan and records the prompts it was sent."""
    prompts = []

    def install(plan: dict):
        def structured(prompt, schema, model=None):
            prompts.append(prompt)
            return llm.Reply(text=json.dumps(plan), prompt=prompt, model="fake", prompt_tokens=300,
                             reply_tokens=30, seconds=1.0)

        monkeypatch.setattr(llm, "structured", structured)
        return prompts

    return install


def test_s9_is_s8_with_examples_in_the_plan_prompt():
    assert S9.builds_on == "s8_result_checks"
    assert S9.pipeline == S8.pipeline and DB.schemas == S8.database(DATASET).schemas
    for hook in ("build_context", "validate", "part_sql", "check_part"):
        assert getattr(S9.module, hook) is getattr(S8.module, hook)


def test_without_examples_the_plan_prompt_is_s6s():
    question = "How many {odd} complaints came in?"
    old = s6.PROMPT.format(
        kinds="; ".join(f'"{k}" = {v}' for k, v in s6.KINDS.items()) + ".",
        products="; ".join(VOCAB.products),
        metrics="; ".join(f"{m.name} ({m.description.rstrip('.')})" for m in s6.METRICS.values()),
        words=", ".join(sorted({p for t in s6.TERMS.values() for p in t.get("says", []) if not p.startswith("(")})),
        question=question)
    assert s6.prompt(question, VOCAB) == old
    with_examples = s6.prompt(question, VOCAB, s9.EXAMPLES_TEXT)
    assert with_examples == old.replace("\n\nQuestion: ", f"\n\n{s9.EXAMPLES_TEXT}\n\nQuestion: ")


def test_the_planner_gets_the_examples_before_the_question(planner):
    prompts = planner(full_plan(s9.EXAMPLES[0][1]))
    s9.plan_parts("How many complaints came in?", DB)
    assert s9.EXAMPLES_TEXT in prompts[0] and prompts[0].endswith("\n\nQuestion: How many complaints came in?")
    for question, plan in s9.EXAMPLES:  # shown as compact JSON, with only the fields that aren't empty
        assert f"Example question: {question}\nIts plan: " in s9.EXAMPLES_TEXT


@needs_full_data("the examples use values, such as the 'Fax' channel, that only the full data has")
def test_the_examples_fill_in_every_field_with_values_the_form_allows():
    schema = s6.schema(VOCAB)["properties"]["parts"]["items"]["properties"]
    filled = set()
    for _, plan in s9.EXAMPLES:
        for part in plan["parts"]:
            assert set(part) <= set(schema)
            for field, value in part.items():
                if "enum" in schema[field]:
                    assert value in schema[field]["enum"], (field, value)
                if value not in ("", 0, "most"):  # "most" is order's default
                    filled.add(field)
    assert filled == set(schema)
    kinds = {p["kind"] for _, plan in s9.EXAMPLES for p in plan["parts"]}
    assert kinds == set(s6.KINDS) - {"other"}  # every kind code writes, and out_of_scope
    assert any(plan.get("guessed_words") for _, plan in s9.EXAMPLES)
    assert len(s9.EXAMPLES) == 8


# Examples whose questions have no rows in the 500-row sample.
ROWS_ONLY_IN_FULL_DATA = {
    3: "the sample has no student loan complaints closed with non-monetary relief in 2018-2022",
    5: "the sample has no late answers to servicemembers",
    6: "company_severity ranks no payday lender in the sample (500-complaint minimum)",
    7: "the sample has no faxed money transfer complaints",
    8: "the sample has no serious vehicle loan problems in the last 3 years",
}


@pytest.mark.parametrize("question, plan", [
    pytest.param(question, plan, id=f"example{n}",
                 marks=[needs_full_data(ROWS_ONLY_IN_FULL_DATA[n])] if n in ROWS_ONLY_IN_FULL_DATA else [])
    for n, (question, plan) in enumerate(s9.EXAMPLES, start=1)])
def test_code_writes_each_examples_sql_and_it_returns_rows(planner, question, plan):
    planner(full_plan(plan))
    parsed, _ = s9.plan_parts(question, DB)
    assert len(parsed.parts) == len(plan["parts"])
    answers = []
    for part in parsed.parts:
        if part.out_of_scope:
            continue
        sql = s9.part_sql(part, answers)
        assert sql is not None, part.ask  # code writes it: the plan names only what the data has
        columns, rows = DB.run(sql_checker.check_sql(sql, DB))
        assert rows, part.ask
        answers.append(Answer(text="", sql=sql, columns=columns, rows=rows))


def words(text: str) -> set[str]:
    stop = {"the", "a", "an", "of", "to", "in", "and", "or", "for", "by", "with", "about", "are", "is", "was",
            "were", "do", "did", "how", "many", "what", "which", "that", "them", "from", "got", "get", "most"}
    return {w for w in re.findall(r"[a-z0-9']+", text.lower()) if w not in stop}


def test_no_example_is_close_to_a_benchmark_question():
    questions = [c.question for c in benchmark.load_cases()]
    for example, _ in s9.EXAMPLES:
        mine = words(example)
        closest = max(len(mine & words(q)) / len(mine | words(q)) for q in questions)
        assert closest < 0.4, example

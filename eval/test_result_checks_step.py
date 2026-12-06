"""Checks for s8, the result checks (architecture/s8_result_checks). The checks run on
made-up results; the retry runs on the loaded dataset with a faked LLM (no Ollama).

    - s8 is s7 plus the checks switch, which needs the plan;
    - each check fires on its sign and stays quiet on a result that fits the question;
    - a suspicious part is tried once more by the model, with the warning: the retry is
      kept if it passes, else the first result stays with a caveat; a tie only gets one.

The questions here are made up, never taken from the benchmark: the benchmark is the
test, so the checks can't be tuned to it.
"""

import json

import pytest

import architecture
from architecture import ArchitectureError, Pipeline, parse_pipeline
from architecture.s8_result_checks import context as s8
from pipeline import datasets
from query import llm
from query.answer_composer import Answer
from query.ask import ask
from query.plan import Part

DATASET = datasets.get()
S7, S8 = architecture.load("s7_name_matching"), architecture.load("s8_result_checks")
FROM = s8.s6.FROM


def part(ask_: str, **spec) -> Part:
    return Part(ask_, {"kind": "count", "by": "", "top": 0, "measure": "", "terms": [], **spec})


def result(columns, rows, sql="SELECT 1") -> Answer:
    return Answer(text="", sql=sql, columns=columns, rows=rows)


def kinds(warnings) -> list[str]:
    return [w.kind for w in warnings]


def test_s8_is_s7_plus_the_checks_switch():
    assert (S8.tables, S8.prompt_template, S8.builds_on) == (S7.tables, S7.prompt_template, "s7_name_matching")
    assert S8.pipeline == Pipeline(repair=1, plan=True, checks=True)
    assert s8.plan_parts is S7.module.plan_parts and s8.part_sql is S7.module.part_sql
    assert s8.build_context is S7.module.build_context
    assert parse_pipeline({"plan": True, "checks": True}) == Pipeline(plan=True, checks=True)
    for bad in ({"checks": True}, {"plan": True, "checks": "yes"}):
        with pytest.raises(ArchitectureError):
            parse_pipeline(bad)


def test_no_rows_is_suspicious():
    assert kinds(s8.check_part(part("Which banks got complaints from Guam?", kind="breakdown", by="company"),
                               result(["company", "complaints"], []), "llm", None)) == ["no_rows"]


@pytest.mark.parametrize("ask_, spec, n, fires", [
    ("Which 5 states had the most complaints?", {"kind": "breakdown", "by": "state", "top": 5}, 3, True),
    ("Which 5 states had the most complaints?", {"kind": "breakdown", "by": "state", "top": 5}, 5, False),
    ("Which company got the most complaints?", {"kind": "breakdown", "by": "company"}, 40, True),
    ("How many complaints came in each year?", {"kind": "count"}, 1, True),
    ("How many complaints came in per month?", {"kind": "count", "by": "month"}, 12, False),
    ("How many complaints came from Texas?", {"kind": "count"}, 51, True),
    ("How many complaints came from Texas?", {"kind": "count"}, 1, False),
    ("Which mortgage companies are the safest?", {"kind": "safest_companies", "top": 3,
                                                  "terms": ["safest_companies", "no_product_named"]}, 12, False),
])
def test_the_number_of_rows_must_fit_the_question(ask_, spec, n, fires):
    answer = result(["x", "complaints"], [("a", 1)] * n)
    assert kinds(s8.check_part(part(ask_, **spec), answer, "llm", None)) == (["size"] if fires else [])


def test_a_share_or_percent_must_be_one():
    assert s8._out_of_range(result(["share", "pct"], [(0.4, 40.0)])) == ""
    assert "can't be" in s8._out_of_range(result(["share"], [(1.7,)]))
    assert "can't be" in s8._out_of_range(result(["timely_pct"], [(140.0,)]))
    assert "can't be" in s8._out_of_range(result(["relief_rate"], [(-0.2,)]))
    assert s8._out_of_range(result(["complaints"], [(-1,)])) == ""  # not a share


def test_code_sql_with_no_filter_for_a_condition_the_question_names():
    sql = f"SELECT count(*) AS complaints {FROM} WHERE true"
    warning = s8._left_out(part("How many complaints have no ZIP code recorded?"), sql)
    assert warning.kind == "condition_left_out" and '"no zip recorded"' in warning.text
    assert s8._left_out(part("How many complaints are there in total?"), sql) is None
    rate = part("What share of complaints got a timely response?", kind="share", measure="timely_response_rate")
    assert s8._left_out(rate, f"SELECT avg(1) AS share {FROM} WHERE true") is None  # the measure says it
    yearly = part("How many complaints came in each year?", kind="breakdown", by="year")
    by_year = f"SELECT year(f.date_received) AS year, count(*) {FROM} WHERE true AND year(f.date_received) IS NOT NULL GROUP BY 1"
    assert s8._left_out(yearly, by_year) is None  # a group kept non-empty is no filter
    filtered = f"SELECT count(*) {FROM} WHERE true AND p.product = 'Mortgage'"
    assert s8._left_out(part("How many mortgage complaints were filed by fax?"), filtered) is None  # has a filter


class Rows:
    """A database that answers the widened query with `rows`."""

    def __init__(self, rows):
        self.rows, self.sql = rows, None

    def run(self, sql):
        self.sql = sql
        return [], self.rows


def test_a_tie_at_the_cut_off_is_found_by_asking_for_one_more_row():
    sql = f"SELECT f.state_code AS state, count(*) AS complaints {FROM} WHERE true GROUP BY 1 ORDER BY 2 DESC LIMIT 2"
    answer = result(["state", "complaints"], [("CA", 9), ("TX", 7)], sql)
    db = Rows([("CA", 9), ("TX", 7), ("FL", 7)])
    tie = s8._tie(answer, db)
    assert tie.kind == "tie" and '"TX" and "FL"' in tie.text and db.sql.endswith("LIMIT 3")
    assert s8._tie(answer, Rows([("CA", 9), ("TX", 7), ("FL", 6)])) is None


def test_a_tie_in_a_ranking_is_checked_within_each_product():
    sql = ("SELECT cs.product, cs.company_name, cs.high_pct, cs.medium_pct, cs.complaints FROM company_severity cs "
           "WHERE cs.time_window = 'last 3 years' AND cs.top_product AND cs.worst_rank <= 1 ORDER BY cs.product, cs.worst_rank")
    answer = result(["product", "company_name", "high_pct", "medium_pct", "complaints"],
                    [("A", "X", 5.0, 1.0, 900), ("B", "Z", 4.0, 1.0, 800)], sql)
    db = Rows([("A", "X", 5.0, 1.0, 900), ("A", "Y", 4.0, 1.0, 700), ("B", "Z", 4.0, 1.0, 800), ("B", "W", 4.0, 1.0, 600)])
    tie = s8._tie(answer, db)
    assert '"Z" and "W"' in tie.text and "worst_rank <= 2" in db.sql


def plan_of(question: str, **fields) -> dict:
    part_ = {"question": question, "kind": "count", "product": "", "company": "", "state": "", "issue": "",
             "consumer": "", "channel": "", "response": "", "timely": "", "measure": "", "by": "", "order": "most",
             "top": 0, "uses_part": 0, "reason": "", **fields}
    return {"parts": [part_], "guessed_words": []}


@pytest.fixture
def fake_llm(monkeypatch):
    calls = {"notes": []}

    def install(plan: dict, retry_sql: str):
        monkeypatch.setattr(llm, "structured", lambda prompt, schema, model=None: llm.Reply(
            text=json.dumps(plan), prompt=prompt, model="fake", prompt_tokens=300, reply_tokens=30, seconds=1.0))

        def generate(question, context, template=None, model=None):
            calls["notes"].append(context.rsplit("\n\n", 1)[-1])
            return llm.Reply(text=f"```sql\n{retry_sql}\n```", prompt="the prompt", model="fake", prompt_tokens=100,
                             reply_tokens=10, seconds=0.5, messages=({"role": "user", "content": "the prompt"},))

        monkeypatch.setattr(llm, "generate", generate)
        return calls

    return install


def test_a_suspicious_part_is_retried_and_the_retry_is_kept_when_it_passes(fake_llm):
    question = "How many complaints have no state recorded?"
    calls = fake_llm(plan_of(question), "SELECT count(*) AS complaints FROM fct_complaints WHERE state_code IS NULL")
    answer = ask(question, S8, DATASET.name, use_router=False)
    [entry] = answer.trace.parts
    assert entry["source"] == "code" and entry["kept"] == "retry" and entry["checks"]
    assert "no state recorded" in calls["notes"][0] and calls["notes"][0].startswith("-- A first answer")
    assert answer.rows == S8.database(DATASET).run("SELECT count(*) FROM fct_complaints WHERE state_code IS NULL")[1]
    assert "Check:" not in answer.text


def test_a_retry_that_still_looks_wrong_leaves_the_first_result_with_a_caveat(fake_llm):
    question = "How many complaints have no state recorded?"
    fake_llm(plan_of(question), "SELECT count(*) AS complaints FROM fct_complaints WHERE false GROUP BY state_code")
    answer = ask(question, S8, DATASET.name, use_router=False)
    [entry] = answer.trace.parts
    assert entry["kept"] == "first" and entry["retry"]["checks"] == ["It returned no rows."]
    assert answer.rows == S8.database(DATASET).run("SELECT count(*) FROM fct_complaints")[1]
    assert "Check: The question also says" in answer.text


def test_s7_runs_no_checks(fake_llm):
    question = "How many complaints have no state recorded?"
    calls = fake_llm(plan_of(question), "SELECT 1")
    answer = ask(question, S7, DATASET.name, use_router=False)
    assert "checks" not in answer.trace.parts[0] and calls["notes"] == []

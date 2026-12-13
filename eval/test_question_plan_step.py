"""Checks for s6, the question plan (architecture/s6_question_plan). They need the loaded
dataset and s5's build, but not Ollama: the planner's reply is faked.

    - s6 is s5 plus the plan switch: the same tables, context and repair;
    - code reads the plan with care: a name the part's question doesn't say is dropped,
      a name it says must be in the data, a defined word wins over the form;
    - each kind of part gets SQL that runs and means what the definitions say;
    - a part code can't write goes the plain path; an out-of-scope part gets its reason;
    - a later part can use an earlier part's company;
    - the benchmark scores each part's result.

The questions here are made up, never taken from the benchmark: the benchmark is the
test, so the planner can't be tuned to it.
"""

import json
from types import SimpleNamespace

import pytest

import architecture
from architecture import Pipeline
from architecture.s6_question_plan import context as s6
from eval import run
from eval.full_data import needs_full_data
from pipeline import datasets
from query import llm, sql_checker
from query.answer_composer import Answer
from query.ask import ask
from query.plan import Part

DATASET = datasets.get()
S5, S6 = architecture.load("s5_ready_tables"), architecture.load("s6_question_plan")
DB = S6.database(DATASET)
VOCAB = s6.vocabulary(str(DB.path), tuple(DB.schemas))


def rows(sql: str) -> list[tuple]:
    return DB.run(sql_checker.check_sql(sql, DB))[1]


def raw_part(question: str, **fields) -> dict:
    """One part as the planner writes it: every field, empty unless given."""
    part = {"question": question, "kind": "count", "product": "", "company": "", "state": "", "issue": "",
            "consumer": "", "channel": "", "response": "", "timely": "", "measure": "", "by": "",
            "order": "most", "top": 0, "uses_part": 0, "reason": ""}
    return {**part, **fields}


def read(question: str, **fields) -> Part:
    return s6.read_part(raw_part(question, **fields), question, VOCAB)


def busiest_company() -> str:
    return rows("SELECT c.company_name FROM fct_complaints f JOIN dim_company c USING (company_id) "
                "GROUP BY 1 ORDER BY count(*) DESC, 1 LIMIT 1")[0][0]


def test_s6_is_s5_plus_the_plan_switch():
    assert (S6.tables, S6.prompt_template, S6.builds_on) == ("s5_ready_tables", S5.prompt_template, "s5_ready_tables")
    assert S6.pipeline == Pipeline(repair=1, plan=True) and S5.pipeline == Pipeline(repair=1)
    assert DB.schemas == S5.database(DATASET).schemas
    question = "How many complaints are there?"
    assert S6.build_context(question, DB) == S5.build_context(question, S5.database(DATASET))


def test_the_plan_schema_offers_only_what_code_knows():
    schema = s6.schema(VOCAB)["properties"]["parts"]["items"]["properties"]
    assert schema["product"]["enum"] == ["", *VOCAB.products]
    assert schema["measure"]["enum"] == ["", *s6.METRICS] and schema["by"]["enum"] == ["", *s6.DIMENSIONS]
    assert set(schema["kind"]["enum"]) == set(s6.KINDS)


def test_a_name_the_question_doesnt_say_is_dropped():
    part = read("How many complaints came in last year?", product=VOCAB.products[0], company=busiest_company(),
                issue="anything", state="Texas")
    assert (part.spec["product"], part.spec["company"], part.spec["issue"], part.spec["state"]) == ("", "", "", "")
    assert len(part.spec["dropped"]) == 4 and "not_in_data" not in part.spec


def test_a_name_the_question_says_is_kept_when_the_data_has_it():
    company = busiest_company()
    part = read(f"How many complaints did {company} get from Texas about student loans?",
                company=company.lower(), state="Texas", product="Student loan")
    assert (part.spec["company"], part.spec["state"], part.spec["product"]) == (company, "TX", "Student loan")


def test_a_name_the_data_doesnt_have_sends_the_part_the_plain_way():
    part = read("How many complaints did Acme Lending Corp get?", company="Acme Lending Corp")
    assert part.spec["not_in_data"] == ["company 'Acme Lending Corp'"]
    assert s6.part_sql(part, []) is None


def test_a_product_state_or_defined_word_in_the_wrong_field_is_dropped():
    part = read("How many student loan complaints came from Texas with money back?",
                company="Texas", issue="student loans", product="Student loan")
    assert part.spec["company"] == part.spec["issue"] == "" and "not_in_data" not in part.spec
    part = read("How often did they give money back?", kind="share", issue="money back")
    assert part.spec["issue"] == "" and "not_in_data" not in part.spec
    part = read("How many complaints from older Americans?", state="older_american")
    assert part.spec["state"] == "" and "not_in_data" not in part.spec


def test_a_count_is_grouped_only_when_its_question_names_the_group():
    assert read("How many complaints came from Texas?", state="Texas", by="state").spec["by"] == ""
    assert read("How many complaints per year?", by="year").spec["by"] == "year"
    assert read("Which bank got the most complaints?", kind="breakdown", by="company").spec["top"] == 1
    assert read("Which banks got the most complaints?", kind="breakdown", by="company").spec["top"] == 0


@pytest.mark.parametrize("text, expected", [
    ("in 2023", ["year(f.date_received) = 2023"]),
    ("in March 2024", ["year(f.date_received) = 2024", "month(f.date_received) = 3"]),
    ("since 2022", ["year(f.date_received) >= 2022"]),
    ("after 2019", ["year(f.date_received) > 2019"]),
    ("before 2020", ["year(f.date_received) < 2020"]),
    ("from 2020 to 2023", ["year(f.date_received) BETWEEN 2020 AND 2023"]),
    ("over the years", []),
])
def test_years_in_a_question(text, expected):
    assert s6._years_and_months(text) == expected


def test_a_count_counts_what_its_filters_keep():
    part = read("How many student loan complaints came from Texas last year?", product="Student loan", state="Texas")
    expected = rows("SELECT count(*) FROM fct_complaints f JOIN dim_product p USING (product_id) "
                    "WHERE f.in_last_year AND p.product = 'Student loan' AND f.state_code = 'TX'")
    assert rows(s6.part_sql(part, [])) == expected


def test_a_share_of_a_defined_word_uses_its_approved_meaning():
    """"Money back" is defined over all complaints; the planner's rate metric counts closed
    ones only. The definition wins, and it measures, it doesn't filter."""
    part = read("What share of complaints ended with money back?", kind="share", measure="monetary_relief_rate")
    [(share, pct, complaints)] = rows(s6.part_sql(part, []))
    expected = rows("SELECT avg(CASE WHEN company_response = 'Closed with monetary relief' THEN 1.0 ELSE 0 END), "
                    "count(*) FROM fct_complaints")[0]
    assert (share, complaints) == pytest.approx(expected) and pct == pytest.approx(100 * share) and 0 < share < 1


def test_a_rate_metric_is_a_share_and_a_percent():
    part = read("What share of complaints got a timely response?", kind="share", measure="timely_response_rate")
    [(share, pct, complaints)] = rows(s6.part_sql(part, []))
    assert pct == pytest.approx(100 * share) and complaints == rows("SELECT count(*) FROM fct_complaints")[0][0]


def test_a_breakdown_lists_the_top_n_in_order():
    part = read("Which 5 states had the most complaints in 2023?", kind="breakdown", by="state", top=5)
    found = rows(s6.part_sql(part, []))
    assert len(found) == 5 and [r[1] for r in found] == sorted((r[1] for r in found), reverse=True)


def test_a_breakdown_by_year_is_in_time_order():
    part = read("How many complaints per year since 2020?", kind="count", by="year")
    years = [r[0] for r in rows(s6.part_sql(part, []))]
    assert years == sorted(years) and min(years) >= 2020


@needs_full_data("no company in the sample has 500 complaints")
def test_companies_ranked_by_a_share_need_500_complaints():
    part = read("Which company has the lowest timely response rate?", kind="breakdown", by="company",
                measure="timely_response_rate", order="least")
    [(company, share, pct, complaints)] = rows(s6.part_sql(part, []))
    assert complaints >= 500


@needs_full_data("company_severity ranks only companies with 500 complaints, and none in the sample has them")
def test_the_worst_companies_come_from_the_ready_ranking():
    part = read("Which mortgage companies are the worst?", kind="worst_companies", product="Mortgage")
    expected = rows("SELECT product, company_name, high_pct, medium_pct, complaints FROM company_severity "
                    "WHERE time_window = 'last 3 years' AND product = 'Mortgage' AND worst_rank <= 3 ORDER BY worst_rank")
    assert rows(s6.part_sql(part, [])) == expected and len(expected) == 3
    assert part.spec["guessed"] == "the riskiest"  # "the worst" isn't an approved word: labeled a guess
    assert "guessed" not in read("Which mortgage companies are the riskiest?", kind="worst_companies",
                                 product="Mortgage").spec


def test_the_most_serious_problems_come_from_the_ready_ranking():
    part = read("What are the most serious problems last year?", kind="serious_issues")
    expected = rows("SELECT issue, sub_issue, complaints FROM serious_issues WHERE time_window = 'last year' "
                    "AND product IS NULL AND rank <= 3 ORDER BY rank")
    assert rows(s6.part_sql(part, [])) == expected


def test_a_later_part_uses_an_earlier_parts_company():
    company = busiest_company()
    earlier = Answer(text="", columns=["company", "complaints"], rows=[(company, 10)])
    part = read("How often did it give money back?", kind="share", by="company", uses_part=1)
    sql = s6.part_sql(part, [earlier])
    assert f"c.company_name = {s6._literal(company)}" in sql and "GROUP BY" not in sql
    assert len(rows(sql)) == 1
    assert s6.part_sql(part, [Answer(text="", columns=["issue"], rows=[("x",)])]) is None  # no company to use


def test_a_kind_code_doesnt_write_goes_the_plain_way():
    assert s6.part_sql(read("Show me a complaint about fees", kind="other"), []) is None


@pytest.fixture
def fake_planner(monkeypatch):
    """The planner returns `plan`; the plain path's SQL call returns `sql`."""
    calls = {"generate": []}

    def install(plan: dict, sql: str):
        def structured(prompt, schema, model=None):
            return llm.Reply(text=json.dumps(plan), prompt=prompt, model="fake", prompt_tokens=300,
                             reply_tokens=30, seconds=1.0)

        def generate(question, context, template=None, model=None):
            calls["generate"].append(question)
            return llm.Reply(text=f"```sql\n{sql}\n```", prompt="the prompt", model="fake", prompt_tokens=100,
                             reply_tokens=10, seconds=0.5, messages=({"role": "user", "content": "the prompt"},))

        monkeypatch.setattr(llm, "structured", structured)
        monkeypatch.setattr(llm, "generate", generate)
        return calls

    return install


def test_the_plan_answers_each_part_its_own_way(fake_planner):
    plan = {"parts": [raw_part("How many complaints came in last year?"),
                      raw_part("Why do people complain?", kind="out_of_scope", reason="the data has no reasons"),
                      raw_part("How many complaints did Acme Lending Corp get?", company="Acme Lending Corp"),
                      raw_part("How many complaints came in last year?")],  # repeated: dropped
            "guessed_words": [{"word": "lately", "guess": "recently"}, {"word": "people", "guess": "consumers"}]}
    calls = fake_planner(plan, "SELECT count(*) AS n FROM fct_complaints")
    answer = ask("How many complaints came in last year, why, and how many did Acme get?", S6, DATASET.name,
                 use_router=False)
    assert [p["source"] for p in answer.trace.parts] == ["code", "out_of_scope", "llm"]
    assert calls["generate"] == ["How many complaints did Acme Lending Corp get?"]  # only the part code can't write
    assert len(answer.parts) == 3 and answer.parts[1].route == "out_of_scope" and answer.error_type is None
    assert answer.rows == rows("SELECT count(*) FROM fct_complaints WHERE in_last_year")  # the first part leads
    assert "the data has no reasons" in answer.text
    assert 'Guessed, not an approved meaning: "people"' in answer.text and '"lately"' not in answer.text
    assert answer.trace.plan["parts"][0]["ask"] == "How many complaints came in last year?"
    assert answer.trace.prompt_tokens == 400 and answer.architecture == "s6_question_plan"


def test_a_plan_with_every_part_out_of_scope_is_an_out_of_scope_answer(fake_planner):
    fake_planner({"parts": [raw_part("Will fees go up?", kind="out_of_scope", reason="the future")],
                  "guessed_words": []}, "SELECT 1")
    answer = ask("Will fees go up?", S6, DATASET.name, use_router=False)
    assert answer.error_type == "out_of_scope" and answer.parts[0].route == "out_of_scope"


def test_the_benchmark_scores_each_parts_result():
    case = SimpleNamespace(parts=[SimpleNamespace(key="a", ask="how many", ordered=False),
                                  SimpleNamespace(key="b", ask="which", ordered=False)])
    expected = [SimpleNamespace(columns=["n"], rows=[(7,)]), SimpleNamespace(columns=["company"], rows=[("X",)])]
    first = Answer(text="", columns=["n"], rows=[(7,)])
    second = Answer(text="", columns=["company", "complaints"], rows=[("X", 3)])
    reason = Answer(text="", route="out_of_scope")
    whole = Answer(text="", columns=first.columns, rows=first.rows, parts=[first, reason, second])
    assert run.verdict(case, expected, whole)[:2] == (True, None)
    half = Answer(text="", columns=first.columns, rows=first.rows, parts=[first, reason])
    assert run.verdict(case, expected, half)[:2] == (False, "missing_parts")

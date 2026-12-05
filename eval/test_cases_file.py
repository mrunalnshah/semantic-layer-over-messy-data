"""How eval/cases.yaml is read: one part or several, question sets and definition terms.

No database or LLM needed:
    uv run pytest eval/test_cases_file.py
"""

import textwrap

import pytest

import benchmark
from benchmark import BenchmarkError, load_cases

TERMS = "last_year:\n  means: the calendar year before the data's last day\n"


def cases(tmp_path, yaml_text: str) -> list[benchmark.Case]:
    (tmp_path / "terms.yaml").write_text(TERMS, encoding="utf-8")
    (tmp_path / "cases.yaml").write_text(textwrap.dedent(yaml_text), encoding="utf-8")
    return load_cases(tmp_path / "cases.yaml", tmp_path / "terms.yaml")


def test_one_part_case_keeps_its_id_as_the_answer_key(tmp_path):
    [case] = cases(tmp_path, """
        - id: q1
          question: How many complaints are there?
          categories: [count]
          gold_sql: SELECT count(*) FROM raw_complaints;
    """)
    assert [p.key for p in case.parts] == ["q1"] and case.parts[0].ask == case.question
    assert case.suite == "messy_data" and case.needs == () and not case.multi_part
    assert case.parts[0].gold_sql.endswith("raw_complaints")  # trailing semicolon dropped


def test_several_parts_are_keyed_by_case_and_number(tmp_path):
    [case] = cases(tmp_path, """
        - id: q2
          question: How many complaints did Chase get last year, and what were its top 3 issues?
          categories: [count, ranking, multi_part]
          suite: real_users
          needs: [last_year]
          parts:
            - ask: How many complaints did Chase get last year?
              gold_sql: SELECT 1
            - ask: What were Chase's 3 most common issues last year?
              gold_sql: SELECT 2
              ordered: true
    """)
    assert [p.key for p in case.parts] == ["q2.1", "q2.2"]
    assert [p.ordered for p in case.parts] == [False, True]
    assert case.multi_part and case.suite == "real_users" and case.needs == ("last_year",)


def test_cases_sha_changes_with_any_part(tmp_path):
    text = """
        - id: q3
          question: Two things?
          categories: [count, multi_part]
          parts:
            - {ask: first, gold_sql: SELECT 1}
            - {ask: second, gold_sql: SELECT %s}
    """
    assert benchmark.cases_sha(cases(tmp_path, text % 2)) != benchmark.cases_sha(cases(tmp_path, text % 3))


@pytest.mark.parametrize("bad, problem", [
    ("  gold_sql: SELECT 1\n  parts: [{ask: a, gold_sql: SELECT 1}, {ask: b, gold_sql: SELECT 2}]\n", "not both"),
    ("  parts: [{ask: a, gold_sql: SELECT 1}]\n", "fewer than two parts"),
    ("  parts: [{ask: a, gold_sql: SELECT 1}, {gold_sql: SELECT 2}]\n", "part 2 is missing ask"),
    ("  needs: [yesterday]\n  gold_sql: SELECT 1\n", "doesn't define: yesterday"),
    ("  suite: vibes\n  gold_sql: SELECT 1\n", "unknown suite"),
])
def test_malformed_cases_are_refused(tmp_path, bad, problem):
    with pytest.raises(BenchmarkError, match=problem):
        cases(tmp_path, "- id: q4\n  question: Something?\n  categories: [count, multi_part]\n" + bad)


def test_parts_and_the_multi_part_category_go_together(tmp_path):
    with pytest.raises(BenchmarkError, match="not the category multi_part"):
        cases(tmp_path, "- id: q5\n  question: Two?\n  categories: [count]\n"
                        "  parts: [{ask: a, gold_sql: SELECT 1}, {ask: b, gold_sql: SELECT 2}]\n")
    with pytest.raises(BenchmarkError, match="one part but the category multi_part"):
        cases(tmp_path, "- id: q6\n  question: One?\n  categories: [count, multi_part]\n  gold_sql: SELECT 1\n")

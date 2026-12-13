"""Checks for s5, the ready tables for the hard words (architecture/s5_ready_tables).
They need the loaded dataset, the definitions and s5's build, but not Ollama.

    - s5 is s4 plus ready tables: the same words, prompt and pipeline, its own schema;
    - each time column keeps the complaints its approved SQL keeps on the raw table;
    - every complaint's severity is exact, for every year;
    - the two rankings follow the definitions, computed again from the raw table;
    - code fills in the ranking tables' time window, and the form of "the worst";
    - every term's SQL runs on s5's tables.

Every check compares with terms.yaml's own SQL on the raw table, never with the
benchmark: the benchmark is the test, so the tables can't be tuned to it.
"""

import re

import pytest

import architecture
from architecture.s4_definitions import context as s4
from architecture.s5_ready_tables import context as s5
from eval.full_data import needs_full_data
from pipeline import datasets
from query.executor import Database

DATASET = datasets.get()
S4, S5 = architecture.load("s4_definitions"), architecture.load("s5_ready_tables")
COLUMNS = {"last_3_years": "in_last_3_years", "recently": "in_last_12_months", "last_year": "in_last_year",
           "this_year": "in_this_year", "last_month": "in_last_month",
           "same_period_last_year": "in_same_period_last_year"}
LAST_DAY = 'WITH last_day AS (SELECT max(CAST("Date received" AS DATE)) AS d FROM raw_complaints)\n'
RAW = LAST_DAY + """SELECT {select} FROM raw_complaints r CROSS JOIN last_day
LEFT JOIN issue_severity s ON s.issue IS NOT DISTINCT FROM r."Issue" AND s.sub_issue IS NOT DISTINCT FROM r."Sub-issue"
WHERE {where}"""


def ready(sql: str) -> list[tuple]:
    return S5.database(DATASET).run(sql)[1]


def raw(sql: str) -> list[tuple]:
    return Database(DATASET.db_path, ("main", "definitions")).run(sql)[1]


def test_s5_is_s4_plus_ready_tables():
    assert (S5.prompt_template, S5.pipeline, S5.builds_on, S5.tables) == (
        S4.prompt_template, S4.pipeline, "s4_definitions", "self")
    assert S5.database(DATASET).schemas == ("s5_ready_tables",)  # the severity is in its tables now
    assert set(s5.SQL) == set(s4.SQL) == set(s4.TERMS)


@pytest.mark.parametrize("name", sorted(COLUMNS))
def test_each_time_column_keeps_the_complaints_its_approved_sql_keeps(name):
    expected = raw(RAW.format(select="count(*)", where=" ".join(s4.TERMS[name]["sql"].split())))
    assert ready(f"SELECT count(*) FROM fct_complaints WHERE {COLUMNS[name]}") == expected


def test_every_complaints_severity_is_exact():
    expected = raw(RAW.format(select="s.tier, s.rule, count(*)", where="true") + " GROUP BY ALL ORDER BY ALL")
    assert ready("SELECT severity_tier, severity_rule, count(*) FROM fct_complaints GROUP BY ALL ORDER BY ALL") == expected


def test_the_company_ranking_follows_the_definitions():
    """Recomputed from the raw table with terms.yaml's rules, over the last 3 years, for
    every product with at least one company of 500 complaints."""
    shares = RAW.format(
        select='r."Company" AS company, r."Product" AS product, count(*) AS complaints, '
               "100.0 * count(*) FILTER (WHERE s.tier = 'high') / count(*) AS high_pct, "
               "100.0 * count(*) FILTER (WHERE s.tier = 'medium') / count(*) AS medium_pct",
        where=s4.TERMS["last_3_years"]["sql"]) + " GROUP BY ALL HAVING count(*) >= 500"
    for order, column in (("high_pct DESC, medium_pct DESC", "worst_rank"), ("high_pct, medium_pct", "safest_rank")):
        expected = raw(f"SELECT product, company, n FROM (SELECT product, company, row_number() OVER ("
                       f"PARTITION BY product ORDER BY {order}, complaints DESC, company) AS n FROM ({shares})) "
                       "WHERE n <= 3 ORDER BY ALL")
        assert ready(f"SELECT product, company_name, {column} FROM company_severity WHERE time_window = 'last 3 years' "
                     f"AND product IS NOT NULL AND {column} <= 3 ORDER BY ALL") == expected


@needs_full_data("company_severity ranks only companies with 500 complaints, and none in the sample has them")
def test_the_top_products_follow_the_definition():
    expected = raw(RAW.format(select='r."Product"', where=s4.TERMS["last_3_years"]["sql"])
                   + " GROUP BY 1 HAVING 100.0 * count(*) FILTER (WHERE s.tier = 'high') / count(*) >= 1"
                   " ORDER BY count(*) DESC, 1 LIMIT 4")
    shown = ready("SELECT DISTINCT product FROM company_severity WHERE time_window = 'last 3 years' AND top_product")
    assert sorted(shown) == sorted(expected)


def test_the_serious_issues_follow_the_definition():
    expected = raw(RAW.format(select='r."Issue", r."Sub-issue", count(*) AS n',
                              where=f"s.tier = 'high' AND {s4.TERMS['last_3_years']['sql']}")
                   + ' GROUP BY 1, 2 ORDER BY n DESC, 1, 2 LIMIT 5')
    assert ready("SELECT issue, sub_issue, complaints FROM serious_issues WHERE time_window = 'last 3 years' "
                 "AND product IS NULL ORDER BY rank LIMIT 5") == expected


@pytest.mark.parametrize("question, window, form", [
    ("Which credit card companies are the riskiest?", "last 3 years", "product"),
    ("Which companies are the safest this year?", "this year", "no_product"),
    ("Which mortgage companies had the most serious complaints in 2019?", "2019", "product"),
    ("Is Acme Bank or Zenith Bank worse on serious complaints?", "last 3 years", "compare"),
])
def test_code_fills_in_the_window_and_the_form(question, window, form):
    names = s4.find_terms(question)
    assert s5.window(question, names) == window
    name = next(n for n in names if n in s4.RANKING)
    assert s5._sql(name, names, window) == " ".join(s5.SQL[name][form].replace("{window}", window).split())


def _runnable(name: str) -> str:
    """The term's SQL as a query that runs: placeholders filled, notes in brackets dropped."""
    sql = re.sub(r"\s*\((in company_severity|for one product|company_severity holds)[^)]*\)", "", s5._sql(
        name, s4.find_terms("Which mortgage companies are the safest?") if name in s4.RANKING else [], "last 3 years"))
    sql = sql.replace("<the product, as in dim_product.product>", "'Mortgage'").replace(
        "<the companies named>", "'A', 'B'")
    if sql.startswith("SELECT"):
        return sql
    return ("SELECT count(*) FROM fct_complaints f JOIN dim_company c USING (company_id) "
            f"JOIN dim_product p USING (product_id) WHERE {sql}")


@pytest.mark.parametrize("name", sorted(set(s5.SQL) - {"no_product_named", "company_rate_minimum"}))
def test_every_terms_sql_runs_on_the_ready_tables(name):
    ready(_runnable(name))
    if isinstance(s5.SQL[name], dict):
        for form in ("no_product", "compare"):
            ready(" ".join(s5.SQL[name][form].replace("{window}", "last 3 years").split()).replace(
                "<the companies named>", "'A', 'B'"))

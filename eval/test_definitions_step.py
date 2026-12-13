"""Checks for s4, the approved meanings of vague words (architecture/s4_definitions).
They need the loaded dataset and definitions, but not Ollama.

    - `definitions: true` adds the definitions schema to the search path; it is off by default;
    - s4 is s3 plus the definitions: the same tables, prompt and pipeline;
    - a question without a defined word gets s3's context, unchanged;
    - the lookup finds each term's phrases as whole words, and brings the terms they rely on;
    - each filter term's SQL for s1's tables keeps the complaints its approved SQL keeps;
    - the severity table is shown only when a term reads it.

The lookup is checked on made-up questions, never on the benchmark's: the benchmark is
the test, so the rules can't be tuned to it.
"""

import re

import pytest

import architecture
from architecture.s4_definitions import context as s4
from pipeline import datasets
from query.executor import Database

DATASET = datasets.get()
S3, S4 = architecture.load("s3_sql_repair"), architecture.load("s4_definitions")

# Terms whose SQL is one condition on a complaint (the rest describe a query's shape).
FILTERS = [name for name, sql in s4.SQL.items()
           if not re.search(r"\b(SELECT|WHERE|GROUP BY|HAVING|ORDER BY|top_products|the same query)\b", str(sql))]
JOINS = """WITH last_day AS (SELECT max(date_received) AS d FROM fct_complaints)
SELECT count(*) FROM fct_complaints f
LEFT JOIN dim_company c ON c.company_id = f.company_id
LEFT JOIN dim_product p ON p.product_id = f.product_id
LEFT JOIN dim_issue i ON i.issue_id = f.issue_id
LEFT JOIN issue_severity s ON s.issue IS NOT DISTINCT FROM i.issue AND s.sub_issue IS NOT DISTINCT FROM i.sub_issue
CROSS JOIN last_day WHERE {where}"""
RAW_JOINS = """WITH last_day AS (SELECT max(CAST("Date received" AS DATE)) AS d FROM raw_complaints)
SELECT count(*) FROM raw_complaints r
LEFT JOIN issue_severity s ON s.issue IS NOT DISTINCT FROM r."Issue" AND s.sub_issue IS NOT DISTINCT FROM r."Sub-issue"
CROSS JOIN last_day WHERE {where}"""


def test_definitions_schema_is_off_unless_switched_on():
    for name in architecture.names():
        arch = architecture.load(name)
        assert ("definitions" in arch.database(DATASET).schemas) == arch.definitions, name
    for name in ("s0_raw_schema", "s1_clean_tables", "s2_semantic_layer", "s3_sql_repair"):
        assert not architecture.load(name).definitions, name
    assert S4.database(DATASET).schemas == ("s1_clean_tables", "definitions")


def test_s4_is_s3_plus_definitions_only():
    assert (S4.tables, S4.prompt_template, S4.pipeline, S4.builds_on) == (
        S3.tables, S3.prompt_template, S3.pipeline, "s3_sql_repair")
    question = "How many complaints are there?"
    assert s4.find_terms(question) == []
    assert S4.build_context(question, S4.database(DATASET)) == S3.build_context(question, S3.database(DATASET))


@pytest.mark.parametrize("question, terms", [
    ("How many crypto complaints were there last year?", ["last_year", "crypto"]),
    ("How many complaints came in by the same date last year?", ["same_period_last_year"]),
    ("Which mortgage companies are the safest?",
     ["last_3_years", "serious", "safest_companies", "company_rate_minimum"]),
    ("Which companies are the riskiest?",
     ["last_3_years", "serious", "worst_companies", "no_product_named", "company_rate_minimum"]),
    ("Which credit card companies had the most serious complaints in 2019?",
     ["serious", "worst_companies", "company_rate_minimum"]),
    ("How many serious complaints were there in March?", ["serious"]),
    ("Is Acme Bank or Zenith Bank worse on serious complaints?", ["last_3_years", "serious", "worst_companies"]),
    ("Which lenders most often give money back?", ["last_3_years", "company_rate_minimum", "money_back"]),
    ("Among lenders with at least 2,000 complaints, which most often give money back?", ["money_back"]),
    ("Were there any scam complaints about the big banks?", ["big_banks", "scams"]),
    ("How seriously do the companies take a complaint?", []),
])
def test_lookup_finds_the_terms_and_what_they_rely_on(question, terms):
    assert s4.find_terms(question) == terms


def test_every_term_has_sql_for_the_clean_tables():
    assert set(s4.SQL) == set(s4.TERMS)
    assert {"last_year", "serious", "big_banks", "crypto"} <= set(FILTERS)


@pytest.mark.parametrize("name", FILTERS)
def test_each_filter_keeps_the_complaints_its_approved_sql_keeps(name):
    """Counted on s1's tables with s4's SQL, and on the raw table with terms.yaml's SQL.
    A term that reads the severity table may lose a few old complaints: dim_issue holds
    today's issue names, while issue_severity is keyed by the names as filed."""
    clean_where = str(s4.SQL[name]).split("--")[0]
    raw_where = re.split(r"\bWHERE\b", " ".join(str(s4.TERMS[name]["sql"]).split()), maxsplit=1)[-1]
    clean = S4.database(DATASET).run(JOINS.format(where=clean_where))[1][0][0]
    raw = Database(DATASET.db_path, ("main", "definitions")).run(RAW_JOINS.format(where=raw_where))[1][0][0]
    if "issue_severity" in s4.TERMS[name].get("reads", []):
        assert raw * 0.9 <= clean <= raw, (clean, raw)
    else:
        assert clean == raw


def test_the_severity_table_is_shown_only_when_a_term_reads_it():
    db = S4.database(DATASET)
    ranking = S4.build_context("Which companies are the riskiest?", db)
    assert "CREATE TABLE issue_severity" in ranking and "HAVING count(*) >= 500" in ranking
    banks = S4.build_context("How many complaints did the big banks get last year?", db)
    assert "CREATE TABLE issue_severity" not in banks
    assert "'WELLS FARGO & COMPANY'" in banks and "WITH last_day AS" in banks

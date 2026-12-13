"""Checks for the chat UI's rendering (query/chat.py), on made-up answers: no Ollama, no data.

    - a one-part answer renders as before: its text, SQL, table and assumptions;
    - an answer with several parts shows every part: its question, text, SQL and table,
      including a part the data can't answer and a part whose SQL failed; then the plan's
      notes and guesses, and each assumption once;
    - decimals are rounded for reading;
    - the date note: no note when time words or a ready table's time window limit the dates.
"""

import pytest

from query import answer_composer
from query.answer_composer import Answer, Trace
from query.chat import to_markdown


def test_a_one_part_answer_shows_its_text_sql_table_and_assumptions():
    text = to_markdown(Answer(text="Returned 2 row(s).", sql="SELECT 1", columns=["a"], rows=[(1,), (2,)],
                              assumptions=["Data is all complaints."]))
    assert text.startswith("**Returned 2 row(s).**") and "```sql\nSELECT 1\n```" in text
    assert "| a |\n| --- |\n| 1 |\n| 2 |" in text and "- Data is all complaints." in text


def test_every_part_is_shown_with_its_own_sql_and_table():
    first = Answer(text="Returned 1 row(s).", sql="SELECT 'x' AS issue", columns=["issue"], rows=[("x",)],
                   assumptions=["Data is all complaints."])
    second = Answer(text="Returned 2 row(s).", sql="SELECT 'A' AS company", columns=["company"],
                    rows=[("A",), ("B",)], assumptions=["Data is all complaints."])
    third = Answer(text="Can't answer from this data: no reasons are recorded.", route="out_of_scope")
    fourth = Answer(text="", sql="SELECT nope", error="Unknown column: nope", error_type="unknown_column")
    trace = Trace(parts=[{"ask": "What are the most serious complaints?"}, {"ask": "Which companies have them?"},
                         {"ask": "Why?"}, {"ask": "How many?"}])
    combined = Answer(
        text="\n".join(["1. ...", "2. ...", "3. ...", "4. ...", '"Acme" read as the company ACME INC (by a short name).']),
        sql="-- part 1\n...", columns=first.columns, rows=first.rows,
        assumptions=[*first.assumptions, *second.assumptions], trace=trace, parts=[first, second, third, fourth])
    text = to_markdown(combined)
    assert text.index("### Part 1: What are the most serious complaints?") < text.index(
        "### Part 2: Which companies have them?") < text.index("### Part 3: Why?") < text.index("### Part 4: How many?")
    assert "| issue |\n| --- |\n| x |" in text and "| company |\n| --- |\n| A |\n| B |" in text
    assert "```sql\nSELECT 'A' AS company\n```" in text
    assert "*Can't answer from this data: no reasons are recorded.*" in text
    assert "**Couldn't answer:** Unknown column: nope" in text
    assert '- "Acme" read as the company ACME INC (by a short name).' in text
    assert text.count("Data is all complaints.") == 1  # shared assumptions shown once


def test_decimals_are_rounded_for_reading_and_other_values_kept():
    text = to_markdown(Answer(text="Returned 1 row(s).", sql="SELECT 1", columns=["pct", "share", "n", "year", "x"],
                              rows=[(37.193627450980394, 0.04125, 90936, 2018, None)]))
    assert "| 37.19 | 0.0413 | 90936 | 2018 | None |" in text


class FakeDb:
    """Answers only the load-info query, as pipeline/load.py writes it."""
    def run(self, sql, **_):
        return (["rows_loaded", "csv_rows", "snapshot_date", "first_date_received", "last_date_received"],
                [(100, 100, None, "2011-12-01", "2026-11-09")])


@pytest.mark.parametrize("sql, expected", [
    ("SELECT count(*) FROM fct_complaints", "No date filter: covers every complaint received from 2011-12-01"),
    ("SELECT count(*) FROM fct_complaints WHERE year(date_received) = 2024", None),
    ("SELECT count(*) FROM fct_complaints f WHERE f.in_last_month", None),
    ("SELECT * FROM company_severity cs WHERE cs.time_window = 'last 3 years'", "Time window: last 3 years."),
])
def test_the_date_note_knows_time_words_and_ready_tables(sql, expected):
    notes = answer_composer._assumptions(sql, FakeDb())
    dated = [n for n in notes if n.startswith(("No date filter", "Time window"))]
    assert (dated[0].startswith(expected) if expected else not dated), notes

"""Checks for s7, name matching (architecture/s7_name_matching). The matching rules run on
a small made-up list of names; the short-name list and the whole plan run on the loaded
dataset and s5's build. No Ollama: the planner's reply is faked.

    - s7 is s6 plus name matching: the same tables, switches and SQL;
    - every short name points to one of the 50 largest companies, as written in the data;
    - a company matches by short name, by name, by its first words, or by a typo, and
      the one with the most complaints wins; a short word must be exact;
    - issue words match the issue sharing two thirds of them, within the product;
    - the answer names each match, and says when issue words matched nothing.

The names here are made up or taken from the data's largest companies, never from the
benchmark: the benchmark is the test, so the matching can't be tuned to it.
"""

import json

import pytest

import architecture
from architecture import Pipeline
from architecture.s6_question_plan import context as s6
from architecture.s7_name_matching import context as s7
from eval.full_data import needs_full_data
from pipeline import datasets
from query import llm
from query.ask import ask
from query.plan import Part

DATASET = datasets.get()
S6, S7 = architecture.load("s6_question_plan"), architecture.load("s7_name_matching")


class Names:
    """A made-up database holding only what the matcher reads."""
    COMPANIES = [("ACME BANKING CORPORATION", 900), ("Acme Banking Services LLC", 50), ("ORBIT CREDIT UNION", 300),
                 ("ACE LENDING GROUP, LLC", 40), ("Ace Lending Group Inc", 10), ("Wells Fargo & Company", 700), ("Northwind Financial, Inc.", 20)]
    ISSUES = [("Credit card", "Fees or interest", 500), ("Credit card", "Charged upfront or unexpected fees", 5),
              ("Mortgage", "Trouble during payment process", 400), ("Mortgage", "Charged upfront or unexpected fees", 30)]

    def run(self, sql):
        return ([], self.COMPANIES) if "dim_company" in sql else ([], self.ISSUES)


@pytest.fixture
def names(monkeypatch):
    monkeypatch.setattr(s7, "aliases", lambda: (("Acme", "ACME BANKING CORPORATION"), ("ORB", "ORBIT CREDIT UNION"),
                                                ("Gone", "NOT IN THE DATA")))
    return s7.Matcher(Names())


def test_s7_is_s6_plus_name_matching():
    assert (S7.tables, S7.prompt_template, S7.builds_on) == (S6.tables, S6.prompt_template, "s6_question_plan")
    assert S7.pipeline == S6.pipeline == Pipeline(repair=1, plan=True)
    assert s7.part_sql is s6.part_sql and s7.validate is s6.validate


@needs_full_data("the short names list companies that are among the 50 largest only in the full data")
def test_every_short_name_points_to_one_of_the_50_largest_companies():
    db = S7.database(DATASET)
    largest = {r[0] for r in db.run("SELECT c.company_name FROM fct_complaints f JOIN dim_company c USING (company_id) "
                                    "GROUP BY 1 ORDER BY count(*) DESC, 1 LIMIT 50")[1]}
    rows = s7.aliases()
    assert rows and {company for _, company in rows} <= largest
    assert len({alias.lower() for alias, _ in rows}) == len(rows)  # one company per short name


@pytest.mark.parametrize("name, words", [
    ("WELLS FARGO & COMPANY", ("wells", "fargo")),
    ("BANK OF AMERICA, NATIONAL ASSOCIATION", ("bank", "of", "america")),
    ("CITIBANK, N.A.", ("citibank",)),
    ("I.C. System, Inc.", ("ic", "system")),
])
def test_a_name_loses_its_punctuation_and_legal_endings(name, words):
    assert s7.norm(name) == words


@pytest.mark.parametrize("said, name, how", [
    ("acme", "ACME BANKING CORPORATION", "a short name"),
    ("Orbit Credit Union", "ORBIT CREDIT UNION", "its name"),
    ("wells fargo and co", "Wells Fargo & Company", "its name"),
    ("Ace Lending", "ACE LENDING GROUP, LLC", "its name"),  # 2 names shorten to it: the one with more complaints
    ("Acme Banking", "ACME BANKING CORPORATION", "its name"),
    ("Northwind", "Northwind Financial, Inc.", "the start of its name"),
    ("Nortwind Financial", "Northwind Financial, Inc.", "the closest name"),
    ("Wells Frago", "Wells Fargo & Company", "the closest name"),
    ("Orbit Credit Union Bank", "ORBIT CREDIT UNION", "its name"),
])
def test_a_company_matches_its_name_in_the_data(names, said, name, how):
    assert names.company(said) == s7.Found(name, how)


@pytest.mark.parametrize("said", ["Acme Lending", "Ac Lending", "Zenith Bank", "banks", "the big lenders", "Gone"])
def test_a_company_with_no_good_match_matches_nothing(names, said):
    assert names.company(said) is None


def test_a_typo_needs_a_word_of_5_letters():
    assert s7._typo_of(("frago",), ("fargo",)) and s7._typo_of(("citybank",), ("citibank",))
    assert not s7._typo_of(("acme",), ("ace",)) and not s7._typo_of(("equifacts",), ("equifax",))
    assert s7._typo_of(("pay", "pal"), ("paypal",))


def test_issue_words_match_the_issue_sharing_most_of_them(names):
    assert names.issue("charged fees") == "Charged upfront or unexpected fees"
    assert names.issue("fees and interest", "Credit card") == "Fees or interest"
    assert names.issue("trouble paying", "Mortgage") is None  # 1 of 2 words: not enough
    assert names.issue("problems with the payment process") == "Trouble during payment process"
    assert names.issue("charged fees", "Student loan") is None  # no issue filed about the product
    assert names.issue("complaints") is None


def plan_part(question: str, **fields) -> tuple[Part, dict]:
    raw = {"question": question, "kind": "count", "product": "", "company": "", "state": "", "issue": "",
           "consumer": "", "channel": "", "response": "", "timely": "", "measure": "", "by": "", "order": "most",
           "top": 0, "uses_part": 0, "reason": "", **fields}
    vocab = s6.Vocabulary(products=("Credit card", "Mortgage"), companies={}, issues={}, states={},
                          responses=(), channels=())
    return s6.read_part(raw, question, vocab), raw


def test_a_matched_name_is_used_and_named_in_the_answer(names):
    part, raw = plan_part("How many complaints did Wells Frago get about charged fees?", company="Wells Frago",
                          issue="charged fees")
    notes = []
    s7.match_names(part, raw, names, notes)
    assert (part.spec["company"], part.spec["issue"]) == ("Wells Fargo & Company", "Charged upfront or unexpected fees")
    assert "not_in_data" not in part.spec
    assert notes == ['"Wells Frago" read as the company Wells Fargo & Company (by the closest name).',
                     '"charged fees" read as the issue "Charged upfront or unexpected fees".']


def test_an_unmatched_company_still_goes_to_the_model_and_unmatched_issue_words_are_left_out(names):
    part, raw = plan_part("How many complaints did Zenith Bank get about rude staff?", company="Zenith Bank",
                          issue="rude staff")
    notes = []
    s7.match_names(part, raw, names, notes)
    assert part.spec["not_in_data"] == ["company 'Zenith Bank'"] and s7.part_sql(part, []) is None
    assert part.spec["issue"] == "" and "issue 'rude staff'" in part.spec["dropped"]
    assert notes == ['"rude staff" matches no issue in the data, so it was left out.']


def test_ordinary_words_in_the_company_field_are_dropped(names):
    part, raw = plan_part("How many complaints did mortgage lenders get?", company="mortgage lenders")
    s7.match_names(part, raw, names, [])
    assert "not_in_data" not in part.spec and part.spec["company"] == ""


def test_the_parts_the_model_writes_get_the_real_names_of_short_names():
    section = s7.names_section("Is BofA worse than JPMorgan Chase? Did they discover the fraud?")
    assert "\"BofA\" is c.company_name = 'BANK OF AMERICA, NATIONAL ASSOCIATION'" in section
    assert "\"JPMorgan Chase\" is c.company_name = 'JPMORGAN CHASE & CO.'" in section
    assert '"Chase"' not in section and "DISCOVER" not in section  # inside a longer name; the verb, not the bank
    assert s7.names_section("How many complaints are there?") == ""


def test_the_plan_uses_the_matched_name_and_says_so(monkeypatch):
    plan = {"parts": [{"question": "How many complaints did BofA get last year?", "kind": "count", "product": "",
                       "company": "BofA", "state": "", "issue": "", "consumer": "", "channel": "", "response": "",
                       "timely": "", "measure": "", "by": "", "order": "most", "top": 0, "uses_part": 0,
                       "reason": ""}], "guessed_words": []}
    monkeypatch.setattr(llm, "structured", lambda prompt, schema, model=None: llm.Reply(
        text=json.dumps(plan), prompt=prompt, model="fake", prompt_tokens=300, reply_tokens=30, seconds=1.0))
    monkeypatch.setattr(llm, "generate", lambda *a, **k: pytest.fail("code writes this part's SQL"))
    answer = ask("How many complaints did BofA get last year?", S7, DATASET.name, use_router=False)
    expected = S7.database(DATASET).run(
        "SELECT count(*) FROM fct_complaints f JOIN dim_company c USING (company_id) "
        "WHERE f.in_last_year AND c.company_name = 'BANK OF AMERICA, NATIONAL ASSOCIATION'")[1]
    assert answer.error_type is None and answer.rows == expected
    assert '"BofA" read as the company BANK OF AMERICA, NATIONAL ASSOCIATION (by a short name).' in answer.text
    assert answer.trace.plan["notes"] and answer.trace.parts[0]["source"] == "code"

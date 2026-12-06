"""s4 context: s3's (s1's clean tables plus the semantic layer), then the approved meaning
of each vague word the question uses.

Code, not the LLM, finds the words. Each term in definitions/terms.yaml lists how
questions put it (`says`); a term is found when one of those phrases is in the question,
as whole words, ignoring case, a leading "the" and a plural "s". A phrase inside a longer
phrase of another term counts only for the longer one ("by the same date last year" is
not "last year"). Some terms bring others, as terms.yaml defines them:
  - "the worst", "the safest" and "the most serious" are defined through "serious";
  - a ranking of companies by a share needs the 500-complaint minimum, unless the
    question sets its own; a ranking of the worst or safest needs the per-product rule
    when the question names no product;
  - "Is A or B worse?" compares the companies it names, so it needs neither;
  - serious complaints, or a ranking by a share, use the last 3 years when the question
    names no time (no time word, year or month).
A vague word with no definition isn't caught here: s6's plan lists such words.

Each found term goes into the prompt with its approved meaning (terms.yaml) and SQL that
applies it to s1's tables (terms_sql.yaml, in this folder). Only the SQL is rewritten,
because terms.yaml's SQL reads the raw table. When a term needs the severity table, the
prompt also shows that table, which s4 can read (architecture.yaml: definitions: true).
A question without a defined word gets s3's context, unchanged.

Print it from the project root:
    uv run python -m architecture.s4_definitions.context --dataset sample "Which banks are safest?"
"""

import re
from pathlib import Path

import yaml

from architecture.s1_clean_tables.context import assumptions, render  # noqa: F401  (assumptions is a hook)
from query.executor import Database

HERE = Path(__file__).resolve().parent
TERMS: dict = yaml.safe_load((HERE.parent.parent / "definitions" / "terms.yaml").read_text(encoding="utf-8"))
SQL: dict = yaml.safe_load((HERE / "terms_sql.yaml").read_text(encoding="utf-8"))

TIME = {"last_year", "this_year", "same_period_last_year", "last_month", "recently", "last_3_years"}
RANKING = {"worst_companies", "safest_companies"}
DEFAULT_WINDOW = {"serious", "most_serious_complaints"} | RANKING
# Words that name one of the 11 current products (dim_product.product), for "names no product".
PRODUCT_WORDS = (
    "credit report", "debt collection", "debt collector", "credit card", "mortgage", "checking",
    "savings", "bank account", "student loan", "vehicle", "car loan", "auto loan", "payday",
    "title loan", "personal loan", "money transfer", "virtual currency", "crypto", "prepaid",
    "debt management", "credit repair", "debt settlement",
)


LINKING = r"(with|have|has|had|get|gets|got|receive|receives|received)"  # "companies with ..." = "companies that had ..."


def _pattern(phrase: str) -> re.Pattern:
    """Whole words, ignoring case, a leading "the" and a plural "s" on the last word; a
    linking "with" also matches have, had, get, got or received."""
    words = re.sub(r"[^a-z0-9%]+", " ", phrase.lower()).split()
    if words and words[0] == "the" and len(words) > 1:
        words = words[1:]
    parts = [LINKING if w == "with" else re.escape(w) for w in words]
    return re.compile(r"\b" + r"\s+".join(parts) + r"s?\b")


PHRASES = {name: [_pattern(p) for p in term.get("says", []) if not p.startswith("(")] for name, term in TERMS.items()}


MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
COMPANIES = r"\b(compan(y|ies)|banks?|lenders?|servicers?|providers?|issuers?|collectors?)\b"
BY_A_SHARE = r"\b(most|least) often\b|\b(highest|lowest|biggest|smallest) (share|rate|percent(age)?|proportion)\b"
OWN_MINIMUM = r"\b(at least|more than|over|a minimum of) [0-9][0-9 ]* complaints?\b"  # "10,000" reads "10 000" here


def find_terms(question: str) -> list[str]:
    """The defined terms the question uses, in terms.yaml's order.

    A phrase found inside a longer phrase of another term counts only for the longer one
    ("by the same date last year" is not "last year"). The terms a found term relies on
    come with it, as terms.yaml defines them.
    """
    text = " ".join(re.sub(r"[^a-z0-9%]+", " ", question.lower()).split())
    spans = {name: [m.span() for p in patterns for m in p.finditer(text)] for name, patterns in PHRASES.items()}
    spans = {name: found for name, found in spans.items() if found}
    found = {name for name, own in spans.items()
             if not all(any(a <= s and e <= b and (a, b) != (s, e) for other, theirs in spans.items()
                            if other != name for a, b in theirs) for s, e in own)}
    if found & RANKING or "most_serious_complaints" in found:
        found.add("serious")  # worst, safest and "the most serious" are defined through it
    # "Is A or B worse?" compares the companies it names: the ranking's order applies, but
    # not the minimum or the split by product, which are for ranking every company.
    said = [text[s:e] for name in found & RANKING for s, e in spans.get(name, [])]
    comparing = bool(said) and all(phrase.startswith("worse") for phrase in said)
    ranking_by_share = not comparing and (bool(found & RANKING) or bool(
        re.search(COMPANIES, text) and re.search(BY_A_SHARE, text) and not re.search(OWN_MINIMUM, text)))
    if ranking_by_share:
        found.add("company_rate_minimum")
    if found & RANKING and not comparing and not any(re.search(r"\b" + re.escape(w), text) for w in PRODUCT_WORDS):
        found.add("no_product_named")
    names_a_time = bool(found & TIME) or re.search(rf"\b(19|20)[0-9]{{2}}\b|\b({MONTHS})\b", text)
    if (found & DEFAULT_WINDOW or ranking_by_share) and not names_a_time:
        found.add("last_3_years")
    return [name for name in TERMS if name in found]


def definitions_section(question: str, db: Database) -> str:
    """The approved meanings of the question's terms, with SQL for s1's tables ('' if none)."""
    names = find_terms(question)
    if not names:
        return ""
    lines = ["-- Approved definitions of words in this question. They were decided by people;",
             "-- where they differ from the glossary above, use these. Their SQL names the tables",
             "-- f = fct_complaints, c = dim_company, p = dim_product, i = dim_issue, s = issue_severity."]
    if names and set(names) & TIME:
        lines += ["-- Time windows count back from the data's last day, never from today:",
                  "--   WITH last_day AS (SELECT max(date_received) AS d FROM fct_complaints)"]
    if any("issue_severity" in TERMS[name].get("reads", []) for name in names):
        columns = db.tables().get("issue_severity", {})
        lines += ["", "CREATE TABLE issue_severity (  -- schema definitions: how serious each Issue and Sub-issue pair is"]
        notes = {"tier": "  -- 'high', 'medium' or 'low'", "rule": "  -- the rule group, e.g. 'fraud_scam'"}
        lines += [f"  {col} {kind}{',' if n < len(columns) - 1 else ''}{notes.get(col, '')}"
                  for n, (col, kind) in enumerate(columns.items())]
        lines += [");",
                  "-- Join it so that every complaint keeps its row:",
                  "--   LEFT JOIN dim_issue i ON i.issue_id = f.issue_id",
                  "--   LEFT JOIN issue_severity s ON s.issue IS NOT DISTINCT FROM i.issue",
                  "--                             AND s.sub_issue IS NOT DISTINCT FROM i.sub_issue"]
    lines.append("")
    for name in names:
        term = TERMS[name]
        said = next((p for p in term.get("says", []) if not p.startswith("(")), name.replace("_", " "))
        lines.append(f'-- "{said}": {" ".join(str(term["means"]).split())}')
        lines.append(f"--   SQL: {' '.join(str(SQL[name]).split())}")
    return "\n".join(lines)


def build_context(question: str, db: Database) -> str:
    """s3's context, then the meanings of the question's defined words."""
    tables_only = Database(db.path, db.schemas[:1])  # s1's schema: the semantic layer documents only it
    extra = definitions_section(question, db)
    return render(tables_only, with_meaning=True) + (f"\n\n{extra}" if extra else "")


if __name__ == "__main__":
    import argparse

    from architecture import load
    from pipeline import datasets

    parser = argparse.ArgumentParser(description="Print the s4 context for a question.")
    parser.add_argument("question", nargs="?", default="")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    args = parser.parse_args()
    print(build_context(args.question, load("s4_definitions").database(datasets.get(args.dataset))))

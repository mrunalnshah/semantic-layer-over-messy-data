"""s5 context: s4's, with the ready tables. The vague words' SQL points to them.

The tables are s5's own schema (dbt/): views of s1's four dimensions, s1's complaints with
each complaint's severity and one yes/no column per time word, and two ready rankings,
company_severity and serious_issues. The context shows them like s2 to s4 show s1's
tables: s1's semantic layer, plus dbt/models/ready_tables.yml for what s5 adds.

The words are found as in s4 (same code, same terms). Each found word goes into the
prompt with its approved meaning (terms.yaml) and SQL for s5's tables (terms_sql.yaml,
in this folder), which is short because the hard part is already in the tables. Code,
not the LLM, also fills in what the SQL needs from the question:
  - the time window of the ranking tables: the time word found, else the one year the
    question names, else the last 3 years (the default for serious complaints and rankings);
  - which form of "the worst" and "the safest": a product named, no product named (the 4
    top products, 3 companies each), or "Is A or B worse?", which compares the companies
    it names over all their complaints, with no minimum.
A question without a defined word gets s4's context with s5's tables.

Print it from the project root:
    uv run python -m architecture.s5_ready_tables.context --dataset sample "Which banks are safest?"
"""

import re
from pathlib import Path

import yaml

from architecture.s1_clean_tables import semantic_layer
from architecture.s1_clean_tables.context import (  # noqa: F401  (assumptions is a hook)
    _create_table, _glossary_section, _metrics_section, assumptions)
from architecture.s4_definitions.context import TERMS, TIME, find_terms
from query.executor import Database

HERE = Path(__file__).resolve().parent
SQL: dict = yaml.safe_load((HERE / "terms_sql.yaml").read_text(encoding="utf-8"))
READY_LAYER = HERE / "dbt" / "models" / "ready_tables.yml"

# The ranking tables' time_window for each time word.
WINDOWS = {"last_3_years": "last 3 years", "recently": "last 12 months", "last_year": "last year",
           "this_year": "this year", "last_month": "last month", "same_period_last_year": "same period last year"}
DEFAULT_WINDOW = "last 3 years"


def layer() -> semantic_layer.SemanticLayer:
    """s1's semantic layer, plus s5's new columns and tables (ready_tables.yml)."""
    merged = semantic_layer.load()
    tables = {t.name: t for t in merged.tables}
    for table in semantic_layer.load(READY_LAYER).tables:
        if table.name in tables:
            tables[table.name].columns += table.columns
        else:
            merged.tables.append(table)
    return merged


def render(db: Database) -> str:
    """Every documented table as CREATE TABLE with its meaning, then the metrics and the
    glossary: s2's context, for s5's tables."""
    merged = layer()
    parts = [f"-- {merged.about}"] if merged.about else []
    for table in merged.tables:
        documented = {c.name: c for c in table.columns}
        columns = [(name, kind, documented.get(name)) for name, kind in db.describe(table.name)]
        header = f"-- {table.name}: {table.description}\n" if table.description else ""
        parts.append(header + _create_table(table.name, columns, with_meaning=True))
    parts += [_metrics_section(merged.metrics), _glossary_section(merged.glossary)]
    return "\n\n".join(p for p in parts if p)


def validate(db: Database) -> list[str]:
    """Checks s1's semantic layer and s5's additions against the freshly built tables."""
    return semantic_layer.validate(layer(), db)


def window(question: str, names: list[str]) -> str:
    """The ranking tables' time window: the time word found, else the one year named, else
    the default (the last 3 years)."""
    found = [WINDOWS[name] for name in names if name in WINDOWS and name != "last_3_years"]
    if found:
        return found[0]
    years = set(re.findall(r"\b(?:19|20)[0-9]{2}\b", question))
    return years.pop() if len(years) == 1 else DEFAULT_WINDOW


def _sql(name: str, names: list[str], time_window: str) -> str:
    """The term's SQL for s5's tables, in the form the question needs."""
    sql = SQL[name]
    if isinstance(sql, dict):  # the worst and the safest have three forms
        comparing = "company_rate_minimum" not in names
        sql = sql["compare"] if comparing else sql["no_product"] if "no_product_named" in names else sql["product"]
    return " ".join(str(sql).replace("{window}", time_window).split())


def definitions_section(question: str) -> str:
    """The approved meanings of the question's terms, with SQL for s5's tables ('' if none)."""
    names = find_terms(question)
    if not names:
        return ""
    time_window = window(question, names)
    lines = ["-- Approved definitions of words in this question. They were decided by people;",
             "-- where they differ from the glossary above, use these. Their SQL names the tables",
             "-- f = fct_complaints, c = dim_company, p = dim_product, cs = company_severity, si = serious_issues."]
    if set(names) & TIME:
        lines.append("-- Time words have ready yes/no columns in fct_complaints: no date arithmetic is needed.")
    lines.append("")
    for name in names:
        term = TERMS[name]
        said = next((p for p in term.get("says", []) if not p.startswith("(")), name.replace("_", " "))
        lines.append(f'-- "{said}": {" ".join(str(term["means"]).split())}')
        lines.append(f"--   SQL: {_sql(name, names, time_window)}")
    return "\n".join(lines)


def build_context(question: str, db: Database) -> str:
    """s5's tables with their meaning, then the meanings of the question's defined words."""
    extra = definitions_section(question)
    return render(db) + (f"\n\n{extra}" if extra else "")


if __name__ == "__main__":
    import argparse

    from architecture import load
    from pipeline import datasets

    parser = argparse.ArgumentParser(description="Print the s5 context for a question.")
    parser.add_argument("question", nargs="?", default="")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    args = parser.parse_args()
    print(build_context(args.question, load("s5_ready_tables").database(datasets.get(args.dataset))))

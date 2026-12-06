"""s8 context: s7, plus a check of each part's result (pipeline: checks: true).

SQL that runs can still answer the wrong question, and only the gold answer can say so
for sure. But some signs need no gold. check_part() looks at each part's result for:

  no rows             a count, list or ranking that came back empty: maybe a wrong name
                      or filter.
  size                the question says how many rows it wants, and the result disagrees:
                      "the top 5" with 3 rows, "which company" with 40, "each year" with 1,
                      "how many" with a list; or a share below 0 or above 100%.
  tie                 a "top N" whose last row ties with the next one left out: the cut is
                      arbitrary. Only a caveat (decided 2026-12-06).
  condition left out  code's SQL has no filter at all, but the question says more than the
                      form used: a word that is neither a common question word, nor the
                      measure's or the grouping's, nor a defined word. s6 and s7 lost most
                      questions this way: code counted every complaint.

The shared step (query/plan.py) sends a suspicious part to the model once more, with the
warning in its prompt; a model-written part gets one more try the same way. The retry
is kept if it passes the checks (other than "condition left out", which reads only
code's SQL). Otherwise the first result stays, with a caveat.

Print a plan, each part's SQL and its checks from the project root (calls Ollama):
    uv run python -m architecture.s8_result_checks.context --dataset sample "How many complaints came in each year?"
"""

import re

from architecture.s1_clean_tables.context import assumptions  # noqa: F401  (a hook)
from architecture.s4_definitions.context import TERMS
from architecture.s6_question_plan import context as s6
from architecture.s7_name_matching import context as s7
from query.executor import Database
from query.plan import Warning

build_context = s7.build_context
validate = s7.validate
plan_parts = s7.plan_parts
part_sql = s7.part_sql

LISTS = {"breakdown", "worst_companies", "safest_companies", "serious_issues"}
# The words that name a group in "each ...", "per ...", "by ...": one row per group.
GROUP_WORDS = {
    "company": "company|companies|bank|banks|lender|lenders|servicer|servicers|firm|firms|bureau|bureaus|issuer|issuers"
               "|collector|collectors|provider|providers",
    "product": "product|products|sub-product|sub-products|type|types|kind|kinds",
    "issue": "issue|issues|problem|problems|reason|reasons|sub-issue|sub-issues",
    "state": "state|states",
    "year": "year|years",
    "month": "month|months",
    "channel": "channel|channels|way|ways|method|methods",
    "response": "response|responses|outcome|outcomes",
}
EACH = re.compile(r"\b(?:each|every|per|by|for all)\s+(?:of\s+the\s+)?(?:\w+\s+){0,2}?(" +
                  "|".join(GROUP_WORDS.values()) + r")\b|\b(yearly|monthly|annually|over time|trend)\b", re.I)
# Words a question uses whatever it asks: never a condition of their own.
QUESTION_WORDS = set(s6._words(
    "how many much what which who whose when where why is are was were be been being there the a an of in on at for "
    "to from by with and or all any total overall number numbers count counts amount complaint complaints received "
    "receive filed file filing came come got get gets getting have has had do does did made make it its they their "
    "them this that these those so far ever so far one ones as than per each every most least top highest lowest "
    "largest smallest biggest common often frequent frequently percent percentage percentages share shares rate "
    "rates proportion fraction portion average mean median list show give tell return find cfpb database data "
    "consumer consumers people customer customers company companies two letter code name names value values "
    "including include included across overall altogether together me us we our i you your sent about "
    "since after before until till between during later earlier"))  # code reads a year: "since 2022" is a filter


def check_part(part, answer, source: str, db: Database) -> list[Warning]:
    """What looks wrong with a part's result; [] when nothing does."""
    if answer.error_type or answer.route == "out_of_scope":
        return []
    spec, terms = part.spec, part.spec.get("terms", [])
    rows, n = answer.rows, len(answer.rows)
    if n == 0:
        return [Warning("no_rows", "It returned no rows.")]
    warnings = _size(part, answer)
    if source == "code":
        tie = _tie(answer, db)
        if tie:
            warnings.append(tie)
        left = _left_out(part, answer.sql)
        if left:
            warnings.append(left)
    return warnings


def _size(part, answer) -> list[Warning]:
    spec, terms = part.spec, part.spec.get("terms", [])
    n = len(answer.rows)
    kind = spec.get("kind")
    top = spec.get("top") if isinstance(spec.get("top"), int) and spec.get("top") > 0 else 0
    each = EACH.search(part.ask)
    per_product = "no_product_named" in terms  # a ranking with no product named: one per product (terms.yaml)
    out = []
    if each and n == 1 and not answer.truncated:
        out.append(Warning("size", f'The question asks for one row per "{each.group(1) or each.group(2)}", '
                                   "but the result has 1 row."))
    elif not each and not per_product:
        if kind in LISTS and top and n != top and not answer.truncated:
            out.append(Warning("size", f"The question asks for {top}, but the result has {n} rows."))
        elif s6.SINGULAR.search(part.ask) and n > 1:
            out.append(Warning("size", f"The question asks for one, but the result has {n} rows."))
        elif kind in ("count", "share") and not spec.get("by") and n > 1:
            out.append(Warning("size", f"The question asks for one number, but the result has {n} rows."))
    bad = _out_of_range(answer)
    if bad:
        out.append(Warning("size", bad))
    return out


def _out_of_range(answer) -> str:
    """A share or percent that can't be one: below 0, a share above 1, a percent above 100."""
    for i, column in enumerate(answer.columns):
        name = column.lower()
        limit = 1.0 if name == "share" else 100.0 if ("pct" in name or "percent" in name) else None
        if limit is None and not any(w in name for w in ("share", "rate", "ratio")):
            continue
        for row in answer.rows:
            value = row[i]
            if isinstance(value, (int, float)) and (value < 0 or (limit is not None and value > limit + 1e-9)):
                return f'The column "{column}" holds {value}, which a share or percent can\'t be.'
    return ""


def _tie(answer, db: Database) -> Warning | None:
    """For code's "top N": whether the last row kept ties with the first one cut off."""
    sql, top = answer.sql, None
    for pattern in (r" LIMIT (\d+)$", r"cs\.(?:worst|safest)_rank <= (\d+)", r"si\.rank <= (\d+)"):
        found = re.search(pattern, sql)
        if found:
            top = int(found.group(1))
            wider = sql[:found.start(1)] + str(top + 1) + sql[found.end(1):]
            break
    if top is None:
        return None
    columns = [c.lower() for c in answer.columns]
    keys = (["high_pct", "medium_pct"] if "high_pct" in columns
            else ["complaints"] if columns[:2] == ["issue", "sub_issue"] else [columns[1]] if len(columns) > 1 else [])
    if not keys:
        return None
    rows = db.run(wider)[1]
    group = columns.index("product") if columns[:1] == ["product"] and "company_name" in columns else None
    by_group: dict = {}
    for row in rows:
        by_group.setdefault(row[group] if group is not None else None, []).append(row)
    name = columns.index("company_name") if "company_name" in columns else 0
    for kept in by_group.values():
        if len(kept) > top:
            last, cut = kept[top - 1], kept[top]
            if all(last[columns.index(k)] == cut[columns.index(k)] for k in keys):
                value = last[columns.index(keys[0])]
                return Warning("tie", f'"{last[name]}" and "{cut[name]}" tie at the cut-off ({keys[0]} {value}); '
                                      f"only the first {top} are shown.")
    return None


def _left_out(part, sql: str) -> Warning | None:
    """Code's SQL with no filter at all, for a question that says more than the form used."""
    where = re.search(r" WHERE (.*?)(?: GROUP BY | ORDER BY |$)", sql)
    if not where:
        return None
    filters = where.group(1)
    for dimension in s6.DIMENSIONS.values():  # a breakdown keeps its groups non-empty: not a filter
        filters = filters.replace(f" AND {dimension} IS NOT NULL", "")
    if filters.strip() != "true":
        return None
    spec, terms = part.spec, part.spec.get("terms", [])
    used = set(QUESTION_WORDS)
    measure = s6.METRICS.get(spec.get("measure") or "")
    if measure:
        used |= set(s6._words(measure.name.replace("_", " ") + " " + measure.description))
    if spec.get("by"):
        used |= set(s6._words(spec["by"].replace("_", " ") + " " + GROUP_WORDS.get(spec["by"], "").replace("|", " ")))
    for term in terms:
        used |= {w for phrase in TERMS[term].get("says", []) for w in s6._words(phrase)}
    left = [w for w in s6._words(part.ask) if w not in used and not w.isdigit()]
    if not left:
        return None
    said = " ".join(dict.fromkeys(left))
    return Warning("condition_left_out",
                   f'The question also says "{said}", but the SQL counts every complaint, with no filter for it.')


if __name__ == "__main__":
    import argparse

    from architecture import load
    from pipeline import datasets
    from query.ask import ask

    parser = argparse.ArgumentParser(description="Answer a question with s8 and print each part's checks.")
    parser.add_argument("question")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    args = parser.parse_args()
    answer = ask(args.question, load("s8_result_checks"), args.dataset, use_router=False)
    print(answer.text, "\n")
    for n, entry in enumerate(answer.trace.parts, 1):
        print(f"{n}. {entry['ask']}\n   {entry['source']}: {entry.get('sql')}\n   checks: {entry.get('checks')}"
              f"\n   retry: {entry.get('retry')}\n   kept: {entry.get('kept', '-')}")

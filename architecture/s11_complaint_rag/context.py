"""s11 context: s10, plus RAG over every complaint (pipeline: rag: always).

The planning, name matching, SQL, checks and answer check are s10's. What s11 adds is the
complaint profiles that the shared RAG step (query/rag.py) embeds into Qdrant and answers
from. With rag: always, every part is answered from them, so s11 measures RAG on its own;
s12 adds a router that picks SQL or RAG for each part.

The CFPB export has no complaint text, only fields, so a profile is built per group, not
per row. Each one states what SQL computed over every complaint in the group:
    overview          the whole data: 1 profile
    company           every company (every complaint is in exactly one of these)
    company_product   each company and product with at least MIN_PAIR complaints
                      (99.6% of complaints; smaller pairs are still in the company's profile)
    product           every product
    issue             every issue, with its sub-issues
    state             every state and territory
and in each: complaints, dates, the last 12 months, per year, the most common products,
issues (all time and in the last 12 months), companies, states, the company's responses,
timely responses, serious complaints (the approved meaning: severity tier high), and the
complaints from servicemembers and older Americans. Time windows count back from the
data's last day, like the ready tables' columns (s5).

Print a few profiles, or answer a question (calls Ollama), from the project root:
    uv run python -m architecture.s11_complaint_rag.context --dataset sample --profiles 3
    uv run python -m architecture.s11_complaint_rag.context --dataset sample "What do people complain about with Wells Fargo?"
"""

from architecture.s1_clean_tables.context import assumptions  # noqa: F401  (a hook)
from architecture.s10_answer_check import context as s10
from query.executor import Database

build_context = s10.build_context
validate = s10.validate
plan_parts = s10.plan_parts
part_sql = s10.part_sql
check_part = s10.check_part

MIN_PAIR = 10  # complaints a company and product need for a profile of their own
TOP = 5        # items in each "most common" list

BASE = """(SELECT c.company_name AS company, c.is_credit_bureau, p.product, p.sub_product, i.issue, i.sub_issue,
    f.state_code AS state, f.date_received, f.company_response, f.timely_response, f.severity_tier,
    f.in_last_12_months, f.in_last_3_years, f.is_servicemember, f.is_older_american, f.submitted_via
  FROM fct_complaints f LEFT JOIN dim_company c USING (company_id) LEFT JOIN dim_product p USING (product_id)
  LEFT JOIN dim_issue i USING (issue_id)) AS b"""

# Each kind of profile: the columns it groups by, and the lists it shows.
KINDS = {
    "overview": ((), ("product", "issue", "company", "state")),
    "company": (("company",), ("product", "issue", "state")),
    "company_product": (("company", "product"), ("sub_product", "issue", "state")),
    "product": (("product",), ("sub_product", "issue", "company", "state")),
    "issue": (("issue",), ("sub_issue", "product", "company", "state")),
    "state": (("state",), ("product", "issue", "company")),
}
LABELS = {"product": "products", "sub_product": "sub-products", "issue": "issues", "sub_issue": "sub-issues",
          "company": "companies", "state": "states"}
RESPONSES = ("Closed with explanation", "Closed with non-monetary relief", "Closed with monetary relief",
             "In progress", "Untimely response", "Closed without relief", "Closed with relief", "Closed")


def documents(db: Database):
    """Every complaint profile, for the RAG index: {"id", "text", "payload"}."""
    _, ((last_day,),) = db.run(f"SELECT max(date_received) FROM {BASE}")
    state_names = dict(db.run("SELECT state_code, state_name FROM dim_location")[1])
    for kind, (keys, lists) in KINDS.items():
        totals = _totals(db, keys)
        if kind == "company_product":
            totals = {k: v for k, v in totals.items() if v["n"] >= MIN_PAIR}
        tops = {(dim, recent): _top(db, keys, dim, recent) for dim in lists for recent in (False, True)
                if not recent or dim == "issue"}
        years = _per_year(db, keys)
        for key, t in totals.items():
            if any(part is None for part in key):
                continue  # a complaint with no company, product, issue or state is in the overview and the others
            fields = dict(zip(keys, key))
            if kind == "state":
                fields["state_name"] = state_names.get(key[0]) or key[0]
            yield {"id": f"{kind}:{'|'.join(map(str, key)) or 'all'}",
                   "text": _text(kind, fields, t, tops, years.get(key, []), key, last_day),
                   "payload": {"kind": kind, **fields, "complaints": t["n"]}}


def _group(keys) -> tuple[str, str]:
    """SELECT and GROUP BY pieces for `keys` (the overview has none)."""
    return (", ".join(keys) + ", ") if keys else "", ("GROUP BY " + ", ".join(keys)) if keys else ""


def _totals(db, keys) -> dict:
    select, group = _group(keys)
    responses = ", ".join(f"count(*) FILTER (WHERE company_response = '{r}') AS \"{r}\"" for r in RESPONSES)
    sql = f"""SELECT {select} count(*) AS n, min(date_received) AS first, max(date_received) AS last,
        count(*) FILTER (WHERE in_last_12_months) AS n12,
        count(*) FILTER (WHERE in_last_3_years) AS n3y,
        count(timely_response) AS has_timely, count(*) FILTER (WHERE timely_response) AS timely,
        count(*) FILTER (WHERE severity_tier = 'high') AS serious,
        count(*) FILTER (WHERE severity_tier = 'high' AND in_last_3_years) AS serious3y,
        count(*) FILTER (WHERE is_servicemember) AS servicemember,
        count(*) FILTER (WHERE is_older_american) AS older,
        bool_or(is_credit_bureau) AS bureau, {responses}
      FROM {BASE} {group}"""
    columns, rows = db.run(sql)
    out = {}
    for row in rows:
        values = dict(zip(columns, row))
        out[tuple(values.pop(k) for k in keys)] = values
    return out


def _top(db, keys, dim, recent: bool) -> dict:
    select, group = _group(keys)
    partition = f"PARTITION BY {', '.join(keys)}" if keys else ""
    where = f"WHERE {dim} IS NOT NULL" + (" AND in_last_12_months" if recent else "")
    sql = f"""SELECT {select} {dim} AS item, count(*) AS n FROM {BASE} {where} {group}{',' if keys else 'GROUP BY'} {dim}
      QUALIFY row_number() OVER ({partition} ORDER BY count(*) DESC, {dim}) <= {TOP}
      ORDER BY n DESC, item"""
    out: dict = {}
    for row in db.run(sql)[1]:
        out.setdefault(tuple(row[:len(keys)]), []).append((row[-2], row[-1]))
    return out


def _per_year(db, keys) -> dict:
    select, group = _group(keys)
    sql = (f"SELECT {select} year(date_received) AS y, count(*) AS n FROM {BASE} {group}{',' if keys else 'GROUP BY'} y "
           "ORDER BY y")
    out: dict = {}
    for row in db.run(sql)[1]:
        out.setdefault(tuple(row[:len(keys)]), []).append((row[-2], row[-1]))
    return out


def _text(kind, fields, t, tops, years, key, last_day) -> str:
    n = t["n"]

    def pct(part, whole=n):
        return f"{100.0 * part / whole:.1f}%" if whole else "0.0%"

    title = {
        "overview": "All complaints in the database",
        "company": f"Company: {fields.get('company')}",
        "company_product": f"Company: {fields.get('company')}. Product: {fields.get('product')}",
        "product": f"Product: {fields.get('product')}",
        "issue": f"Issue: {fields.get('issue')}",
        "state": f"State: {fields.get('state_name')} ({fields.get('state')})",
    }[kind]
    lines = [title if title.endswith(".") else f"{title}.",
             f"Complaints: {n:,}, received from {t['first']} to {t['last']} (the data ends {last_day}). "
             f"In the last 12 months: {t['n12']:,}. In the last 3 years: {t['n3y']:,}."]
    if years:
        recent = years[-6:]
        lines.append("Complaints per year: " + "; ".join(
            f"{y}{' (to ' + str(last_day) + ')' if y == last_day.year else ''}: {c:,}" for y, c in recent) + ".")
    for (dim, recent_only), groups in tops.items():
        items = groups.get(key, [])
        if items:
            label = LABELS[dim]
            when = " in the last 12 months" if recent_only else ""
            lines.append(f"Most common {label}{when}: " + "; ".join(f"{name} ({c:,}, {pct(c, t['n12'] if recent_only else n)})"
                                                                for name, c in items) + ".")
    responses = [(r, t[r]) for r in RESPONSES if t.get(r)]
    if responses:
        lines.append("Company responses: " + "; ".join(f"{r.lower()} {c:,} ({pct(c)})" for r, c in responses) + ".")
    if t["has_timely"]:
        lines.append(f"Timely responses: {t['timely']:,} of {t['has_timely']:,} ({pct(t['timely'], t['has_timely'])}).")
    lines.append(f"Serious (high-severity) complaints: {t['serious']:,} ({pct(t['serious'])}); "
                 f"in the last 3 years: {t['serious3y']:,} ({pct(t['serious3y'], t['n3y'])} of that period's).")
    lines.append(f"From servicemembers: {t['servicemember']:,} ({pct(t['servicemember'])}). "
                 f"From older Americans: {t['older']:,} ({pct(t['older'])}).")
    if kind == "company" and t.get("bureau"):
        lines.append("This company is one of the three nationwide credit bureaus.")
    return " ".join(lines)


if __name__ == "__main__":
    import argparse

    from architecture import load
    from pipeline import datasets
    from query.ask import ask

    parser = argparse.ArgumentParser(description="Print complaint profiles, or answer a question with s11.")
    parser.add_argument("question", nargs="?")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    parser.add_argument("--profiles", type=int, default=0, help="print the first N profiles of each kind")
    args = parser.parse_args()
    arch = load("s11_complaint_rag")
    if args.profiles:
        seen: dict = {}
        for doc in documents(arch.database(datasets.get(args.dataset))):
            kind = doc["payload"]["kind"]
            if seen.get(kind, 0) < args.profiles:
                seen[kind] = seen.get(kind, 0) + 1
                print(f"--- {doc['id']}\n{doc['text']}\n")
    if args.question:
        answer = ask(args.question, arch, args.dataset, use_router=False)
        print(answer.text, "\n")
        for n, entry in enumerate(answer.trace.parts, 1):
            print(f"{n}. {entry['ask']}\n   {entry['source']}: {entry.get('retrieved') or entry.get('sql')}")

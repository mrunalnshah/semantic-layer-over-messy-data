"""s6 context: s5's tables and definitions, plus the question plan (pipeline: plan: true).

The model doesn't write SQL first. One call (plan_parts) splits the question into
standalone parts and fills in a small form for each, as JSON that Ollama holds to a
schema: the kind of answer, the product, company, state and issue, the consumer group,
channel, response or timeliness to filter on, the metric (one of the semantic layer's),
how to group, which end and how many, and whether it needs an earlier part's answer.

Code then writes each part's SQL on s5's tables (part_sql):
  - the defined words come from code, as in s4 and s5: each part's question is searched
    for them, and their approved meaning wins over the form (a time word becomes its yes/no
    column; "the worst" uses company_severity; "the most serious complaints" serious_issues);
  - a company, issue or state is used only if it is in the data as written, ignoring
    case. Matching other spellings is s7's job; until then, such a part goes s5's way;
  - kinds of answer: one count; one share (a rate metric, or the share of a defined
    condition such as money back); a breakdown by one dimension, best or worst first, any
    number of rows, with the 500-complaint minimum when companies are ranked by a share;
    the worst or safest companies; the most serious issues;
  - shares come back as a fraction and as a percent, with the number of complaints:
    extra columns are part of the answer, not a different one.
A part of kind "other", or whose SQL code can't write, goes s5's way: s5's context, the
model's SQL, repair. A part the data can't answer gets the model's one-line reason.

Print a plan from the project root (calls Ollama):
    uv run python -m architecture.s6_question_plan.context --dataset sample "Which bank is safest, and why?"
"""

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from architecture.s1_clean_tables import semantic_layer
from architecture.s1_clean_tables.context import assumptions  # noqa: F401  (a hook)
from architecture.s4_definitions.context import MONTHS, RANKING, TERMS, find_terms
from architecture.s5_ready_tables import context as s5
from query import llm
from query.executor import Database
from query.plan import Part, Plan

build_context = s5.build_context  # for the parts that go s5's way
validate = s5.validate

METRICS = {m.name: m for m in semantic_layer.load().metrics}
RATES = {name for name, m in METRICS.items() if name.endswith("_rate")}  # fractions between 0 and 1
AVERAGES = {"avg_days_to_company", "median_days_to_company"}
COUNT_METRICS = set(METRICS) - RATES - AVERAGES

DIMENSIONS = {
    "company": "c.company_name", "product": "p.product", "sub_product": "p.sub_product", "issue": "i.issue",
    "sub_issue": "i.sub_issue", "state": "f.state_code", "year": "year(f.date_received)",
    "month": "date_trunc('month', f.date_received)", "channel": "f.submitted_via", "response": "f.company_response",
}
# A later part that points back to an earlier one's company ("how often did it ...",
# "that company") uses that part's answer, when the planner didn't say so.
REFERS_BACK = re.compile(r"\b(?:that|this|the same|the|those|these) (?:company|companies|bank|banks|lender|lenders)\b"
                         r"|\b(?:did|does|do|has|have|was|is|were|are) (?:it|they)\b|\bits\b|\btheir\b", re.I)

# A part the planner reads as a ranking of companies, though the question doesn't use an
# approved word for one: ranked as if it said this one.
RANKING_GUESS = {"worst_companies": "the riskiest", "safest_companies": "the safest"}

# "Which company ...?" (one, not "which companies") asks for the top one.
SINGULAR = re.compile(r"\b(?:which|what)\s+(?:one\s+)?(?:company|bank|lender|servicer|firm|product|issue|problem|state"
                      r"|year|month|channel|response)\b", re.I)

# A count or share is listed per group only when its question names the group: the
# planner fills in `by` for questions that ask for one number.
DIMENSION_WORDS = {
    "company": ("company", "bank", "lender", "servicer", "firm"), "product": ("product",),
    "sub_product": ("sub-product", "sub product", "type"), "issue": ("issue", "problem", "reason"),
    "sub_issue": ("sub-issue", "sub issue"), "state": ("state",),
    "year": ("year", "yearly", "annual", "annually"), "month": ("month", "monthly"),
    "channel": ("channel", "submitted", "submit"), "response": ("response", "responded"),
}
TIME_COLUMNS = {"last_3_years": "f.in_last_3_years", "recently": "f.in_last_12_months", "last_year": "f.in_last_year",
                "this_year": "f.in_this_year", "last_month": "f.in_last_month",
                "same_period_last_year": "f.in_same_period_last_year"}
CONDITIONS = ["money_back", "still_open", "serious", "scams"]       # defined words that can be a share's condition
FILTERS = CONDITIONS + ["big_banks", "credit_bureaus", "crypto"]    # defined words that filter complaints
KINDS = {
    "count": "one number: how many complaints (or another count metric)",
    "share": "one number: a share, rate or average, e.g. how often, what percent, how fast",
    "breakdown": "a list per company, product, issue, state, year, month ...: the most, the least, the top N",
    "worst_companies": "the companies with the most serious complaints (by their share of them)",
    "safest_companies": "the companies with the fewest serious complaints (by their share of them)",
    "serious_issues": "the most serious kinds of complaint",
    "other": "anything else the data can answer",
    "out_of_scope": "the data can't answer it: why something happened, opinions, advice, the future",
}
FROM = ("FROM fct_complaints f LEFT JOIN dim_company c USING (company_id) LEFT JOIN dim_product p USING (product_id) "
        "LEFT JOIN dim_issue i USING (issue_id)")
MAX_PARTS = 5
DEFAULT_TOP = 3  # the worst, the safest and the most serious: 3 unless the question gives a number (terms.yaml)

PROMPT = """You plan how to answer a question about the CFPB Consumer Complaint Database: complaints \
from US consumers about financial companies, with each complaint's company, product, issue, state, \
date, channel and the company's response. You don't write SQL: code does, from your plan.

Split the question into its parts, in order. Each part is one thing the user wants to know, \
written as a complete question of its own (repeat the time, place or product it shares with the \
other parts). For each part fill in:
- question: the part as a standalone question, keeping the user's words.
- kind: {kinds}
- product: the product it is about, one of the list, or "".
- company: the company it names, as written, or "". state: the US state it names, or "". \
issue: the issue it names, as written, or "".
- consumer: "servicemember" or "older_american" if it is about those consumers, else "".
- channel, response, timely: filters on how the complaint came in, the company's response, \
and whether it answered on time; "" for none.
- measure: the metric it asks for, one of the list, or "" for a plain count of complaints. \
For a share of a word below such as "money back", leave measure "" and use kind "share".
- by: for a breakdown, what to list per; else "".
- order: "most" or "least": which end it asks for.
- top: how many it asks for: 1 for "which company", the number it gives, 0 for all.
- uses_part: if it needs an earlier part's answer (e.g. "that company"), that part's number; else 0.
- reason: for out_of_scope, one short line on why; else "".
Also list in guessed_words each vague word that the data doesn't define and that is not one of \
the approved words below, with the meaning you guess for it.

Products: {products}
Metrics: {metrics}
Approved words (code knows their meaning, leave them in the question): {words}

Question: {question}"""


@dataclass(frozen=True)
class Vocabulary:
    products: tuple[str, ...]
    companies: dict  # lower-case name -> the name as in the data
    issues: dict
    states: dict     # lower-case code or name -> code
    responses: tuple[str, ...]
    channels: tuple[str, ...]


@lru_cache(maxsize=4)
def vocabulary(db_path: str, schemas: tuple[str, ...]) -> Vocabulary:
    db = Database(Path(db_path), schemas)

    def column(sql):
        return [r[0] for r in db.run(sql)[1] if r[0] is not None]

    states = {}
    for code, name in db.run("SELECT state_code, state_name FROM dim_location")[1]:
        if code:
            states[code.lower()] = code
            if name:
                states[name.lower()] = code
    return Vocabulary(
        products=tuple(column("SELECT DISTINCT product FROM dim_product ORDER BY 1")),
        companies={n.lower(): n for n in column("SELECT DISTINCT company_name FROM dim_company")},
        issues={n.lower(): n for n in column("SELECT DISTINCT issue FROM dim_issue")},
        states=states,
        responses=tuple(column("SELECT DISTINCT company_response FROM fct_complaints ORDER BY 1")),
        channels=tuple(column("SELECT DISTINCT submitted_via FROM fct_complaints ORDER BY 1")),
    )


def schema(vocab: Vocabulary) -> dict:
    """The JSON the plan must fit: Ollama holds the reply to it."""
    def choice(values):
        return {"type": "string", "enum": ["", *values]}

    part = {
        "question": {"type": "string"},
        "kind": {"type": "string", "enum": list(KINDS)},
        "product": choice(vocab.products),
        "company": {"type": "string"},
        "state": {"type": "string"},
        "issue": {"type": "string"},
        "consumer": choice(["servicemember", "older_american"]),
        "channel": choice(vocab.channels),
        "response": choice(vocab.responses),
        "timely": choice(["on_time", "late"]),
        "measure": choice(METRICS),
        "by": choice(DIMENSIONS),
        "order": {"type": "string", "enum": ["most", "least"]},
        "top": {"type": "integer"},
        "uses_part": {"type": "integer"},
        "reason": {"type": "string"},
    }
    guess = {"type": "object", "properties": {"word": {"type": "string"}, "guess": {"type": "string"}},
             "required": ["word", "guess"]}
    return {"type": "object",
            "properties": {"parts": {"type": "array", "items": {"type": "object", "properties": part,
                                                                 "required": list(part)}},
                           "guessed_words": {"type": "array", "items": guess}},
            "required": ["parts", "guessed_words"]}


def prompt(question: str, vocab: Vocabulary, examples: str = "") -> str:
    """The plan prompt. `examples` (s9's worked plans) goes just before the question;
    without it the prompt is s6's, word for word."""
    words = sorted({p for t in TERMS.values() for p in t.get("says", []) if not p.startswith("(")})
    head, ask, _ = PROMPT.rpartition("\n\nQuestion: ")
    text = head.format(
        kinds="; ".join(f'"{k}" = {v}' for k, v in KINDS.items()) + ".",
        products="; ".join(vocab.products),
        metrics="; ".join(f"{m.name} ({m.description.rstrip('.')})" for m in METRICS.values()),
        words=", ".join(words))
    return text + (f"\n\n{examples}" if examples else "") + ask + question


def plan_parts(question: str, db: Database, model: str | None = None,
               examples: str = "") -> tuple[Plan, llm.Reply]:
    """One LLM call plans the question; code reads the plan and checks its names."""
    vocab = vocabulary(str(db.path), tuple(db.schemas))
    reply = llm.structured(prompt(question, vocab, examples), schema(vocab), model)
    try:
        data = json.loads(reply.text)
    except json.JSONDecodeError:
        data = {}
    raw_parts = [p for p in data.get("parts") or [] if isinstance(p, dict)][:MAX_PARTS]
    parts, seen = [], set()
    for n, raw in enumerate(raw_parts, 1):
        part = read_part(raw, question, vocab)
        if _words(part.ask) in seen:  # the planner can repeat a part word for word
            continue
        seen.add(_words(part.ask))
        if n > 1 and not part.spec.get("uses_part") and REFERS_BACK.search(part.ask):
            part.spec["uses_part"] = len(parts)  # "how often did it ...": the part before it
        parts.append(part)
    parts = parts or [Part(question, {"kind": "other", "terms": []})]
    approved = {w for t in TERMS.values() for phrase in t.get("says", []) for w in _words(phrase)}
    guesses = [{"word": part.ask, "guess": f'"{part.spec["guessed"]}", the approved ranking of companies'}
               for part in parts if part.spec.get("guessed")]
    guesses += [g for g in data.get("guessed_words") or []
               if isinstance(g, dict) and g.get("word") and not set(_words(g["word"])) <= approved
               and not find_terms(g["word"])]  # a word of an approved phrase isn't a guess
    return Plan(parts, guesses), reply


def read_part(raw: dict, question: str, vocab: Vocabulary) -> Part:
    """One part of the plan, as code will use it: the defined words found in the part's
    own question, and every name checked twice. A product, company, issue or state the
    part's question doesn't mention is dropped: a 3B model fills in fields the question
    leaves empty. One it mentions must be in the data as written, ignoring case, or the
    part goes s5's way; except a company or issue that is really a product or a state,
    which is dropped (the model put it in the wrong field)."""
    ask = str(raw.get("question") or "").strip() or question
    spec = {k: raw.get(k) for k in ("kind", "product", "consumer", "channel", "response", "timely", "measure",
                                     "by", "order", "top", "uses_part")}
    spec["terms"] = find_terms(ask)
    if spec["kind"] in RANKING_GUESS and not set(spec["terms"]) & RANKING:
        # A ranking the question words in its own way ("the worst"): the approved ranking,
        # found as if the question said its approved word, and labeled as a guess.
        spec["terms"] = find_terms(f"{ask} ({RANKING_GUESS[spec['kind']]})")
        spec["guessed"] = RANKING_GUESS[spec["kind"]]
    dropped = []
    if spec["product"] and not _names_product(spec["product"], ask):
        dropped.append(f"product {spec['product']!r}")
        spec["product"] = ""
    for field, names in (("company", vocab.companies), ("issue", vocab.issues), ("state", vocab.states)):
        said = str(raw.get(field) or "").strip()
        spec[field] = ""
        if not said:
            continue
        if (not _mentions(ask, said) or (field != "state" and _words(said) in _other_names(vocab))
                or (field != "state" and find_terms(said))):  # a defined word ("money back") isn't a name
            dropped.append(f"{field} {said!r}")
        elif names.get(said.lower()):
            spec[field] = names[said.lower()]
        elif field == "state":  # the states are a closed list: anything else isn't one
            dropped.append(f"{field} {said!r}")
        else:
            spec.setdefault("not_in_data", []).append(f"{field} {said!r}")
    if spec["by"] and spec["kind"] != "breakdown" and not any(_mentions(ask, w) for w in DIMENSION_WORDS.get(spec["by"], ())):
        dropped.append(f"by {spec['by']!r}")
        spec["by"] = ""
    if spec["kind"] == "breakdown" and not spec.get("top") and SINGULAR.search(ask):
        spec["top"] = 1  # "Which bank ...?" asks for one; the planner can leave top 0
    if dropped:
        spec["dropped"] = dropped
    if spec["kind"] == "out_of_scope":
        return Part(ask, spec, out_of_scope=str(raw.get("reason") or "").strip() or "the data doesn't hold it")
    return Part(ask, spec)


def _words(text: str) -> tuple[str, ...]:
    """Lower-case words, a plural's s dropped: "Student loans" -> ("student", "loan")."""
    return tuple(w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z0-9]+", text.lower()))


def _mentions(text: str, name: str) -> bool:
    """Whether `text` has `name` in it, word for word."""
    words, wanted = _words(text), _words(name)
    return bool(wanted) and any(words[i:i + len(wanted)] == wanted for i in range(len(words) - len(wanted) + 1))


def _names_product(product: str, text: str) -> bool:
    """Whether `text` names `product`: one of its longer words is in it ("bank account"
    for "Checking or savings account", "credit report" for "Credit reporting ...")."""
    words = set(_words(text))
    return any(w in words or (len(w) > 6 and any(x.startswith(w[:6]) for x in words))
               for w in _words(product) if len(w) >= 4)


def _other_names(vocab: Vocabulary) -> frozenset:
    """Product and state names, as words: what a company or issue can't be."""
    return _names_as_words(vocab.products + tuple(vocab.states))


@lru_cache(maxsize=4)
def _names_as_words(names: tuple[str, ...]) -> frozenset:
    return frozenset(_words(n) for n in names)


def part_sql(part: Part, earlier: list) -> str | None:
    """SQL for the part on s5's tables, written by code; None when code can't write it."""
    s, terms = part.spec, part.spec.get("terms", [])
    if s.get("not_in_data"):
        return None
    company = s.get("company") or ""
    uses = s.get("uses_part") or 0
    if isinstance(uses, int) and 0 < uses <= len(earlier):
        company = _company_in(earlier[uses - 1])
        if not company:
            return None
        if s.get("by") == "company":  # that one company, not every company
            s = {**s, "by": ""}
            part = Part(part.ask, s, part.out_of_scope)
    kind = s.get("kind")
    if "worst_companies" in terms or "safest_companies" in terms:
        return _ranking(part, "worst_companies" if "worst_companies" in terms else "safest_companies", company)
    if "most_serious_complaints" in terms or kind == "serious_issues":
        return _serious_issues(part)
    if kind in ("worst_companies", "safest_companies"):
        return _ranking(part, kind, company)
    if kind not in ("count", "share", "breakdown"):
        return None
    is_share = kind == "share" or s.get("measure") in RATES | AVERAGES
    hit = _hit(s, terms) if is_share else None
    if is_share and hit is None:
        return None
    where = _where(part, company, hit)
    value = _share_columns(hit) if is_share else f"{_count(s)} AS complaints"
    if s.get("by") in DIMENSIONS:
        return _breakdown(s, is_share, value, where)
    if kind == "breakdown":
        return None
    return f"SELECT {value}{', count(*) AS complaints' if is_share else ''} {FROM} WHERE {where}"


def _hit(s: dict, terms: list[str]) -> tuple[str, str] | None:
    """What a share measures: a rate or average metric, a defined condition (money back,
    still open, serious, scams), a response, timeliness, or a count metric."""
    measure = s.get("measure")
    term = next((t for t in CONDITIONS if t in terms), None)
    if term and measure in METRICS and _term_sql(term).removeprefix("f.") in METRICS[measure].sql:
        return "term", term  # the metric measures the defined word: its approved meaning wins
    if measure in RATES or measure in AVERAGES:
        return "metric", measure
    if term:
        return "term", term
    if s.get("response"):
        return "response", s["response"]
    if s.get("timely"):
        return "timely", s["timely"]
    if measure in COUNT_METRICS and measure not in ("complaint_count", "company_count"):
        return "metric", measure
    return None


def _where(part: Part, company: str, hit: tuple[str, str] | None = None, skip: tuple[str, ...] = ()) -> str:
    """The part's filters, as one SQL condition. What a share measures isn't a filter."""
    s, terms = part.spec, part.spec.get("terms", [])
    where = ["true"]
    times = [TIME_COLUMNS[t] for t in terms if t in TIME_COLUMNS]
    if times:
        where.append(times[0] if len(times) == 1 else "(" + " OR ".join(times) + ")")
    else:
        where += _years_and_months(part.ask)
    for term in FILTERS:
        if term in terms and hit != ("term", term) and term not in skip:
            where.append(_term_sql(term))
    if s.get("product"):
        where.append(f"p.product = {_literal(s['product'])}")
    if company:
        where.append(f"c.company_name = {_literal(company)}")
    if s.get("state"):
        where.append(f"f.state_code = {_literal(s['state'])}")
    if s.get("issue"):
        where.append(f"i.issue = {_literal(s['issue'])}")
    if s.get("consumer") == "servicemember":
        where.append("f.is_servicemember")
    elif s.get("consumer") == "older_american":
        where.append("f.is_older_american")
    if s.get("channel"):
        where.append(f"f.submitted_via = {_literal(s['channel'])}")
    if s.get("response") and hit is None:
        where.append(f"f.company_response = {_literal(s['response'])}")
    if s.get("timely") and hit is None:
        where.append("f.timely_response" if s["timely"] == "on_time" else "NOT f.timely_response")
    return " AND ".join(where)


def _years_and_months(text: str) -> list[str]:
    """The years the question names: "in 2024", "since 2022", "before 2020", "from 2020 to
    2023", and a month with one year ("March 2024")."""
    years = sorted(set(re.findall(r"\b(?:19|20)[0-9]{2}\b", text)))
    if len(years) == 2:
        return [f"year(f.date_received) BETWEEN {years[0]} AND {years[1]}"]
    if len(years) != 1:
        return []
    for words, op in (("since|from|starting", ">="), ("after", ">"), ("before|until|prior to", "<")):
        if re.search(rf"\b(?:{words})\s+(?:the\s+start\s+of\s+)?{years[0]}\b", text.lower()):
            return [f"year(f.date_received) {op} {years[0]}"]
    found = [f"year(f.date_received) = {years[0]}"]
    month = re.search(rf"\b({MONTHS})\b", text.lower())
    if month:
        found.append(f"month(f.date_received) = {MONTHS.split('|').index(month.group(1)) + 1}")
    return found


def _term_sql(term: str) -> str:
    return str(s5.SQL[term]).split("(in company_severity")[0].strip()


def _count(s: dict) -> str:
    measure = s.get("measure")
    return METRICS[measure].sql if measure in COUNT_METRICS else "count(*)"


def _share_columns(hit: tuple[str, str]) -> str:
    """A share as columns: the fraction and the percent (an average stays as it is)."""
    what, name = hit
    if what == "metric" and name in AVERAGES:
        return f"{METRICS[name].sql} AS value"
    if what == "metric" and name in RATES:
        return f"{METRICS[name].sql} AS share, 100.0 * {METRICS[name].sql} AS pct"
    hits = {"metric": lambda: METRICS[name].sql,
            "term": lambda: f"count(*) FILTER (WHERE {_term_sql(name)})",
            "response": lambda: f"count(*) FILTER (WHERE f.company_response = {_literal(name)})",
            "timely": lambda: f"count(*) FILTER (WHERE {'' if name == 'on_time' else 'NOT '}f.timely_response)"}
    hit = hits[what]()
    return f"1.0 * {hit} / count(*) AS share, 100.0 * {hit} / count(*) AS pct"


def _breakdown(s: dict, is_share: bool, value: str, where: str) -> str:
    """One row per group of the dimension, most or least first, the top N; companies
    ranked by a share need 500 complaints (company_rate_minimum)."""
    by = s["by"]
    dimension = DIMENSIONS[by]
    first = value.split(" AS ")[0]
    having = " HAVING count(*) >= 500" if by == "company" and is_share else ""
    top = s.get("top") if isinstance(s.get("top"), int) and s.get("top") > 0 else 0
    if by in ("year", "month") and not top:
        order = "1"
    else:
        order = f"{first} {'ASC' if s.get('order') == 'least' else 'DESC'}, 1"
    extra = ", count(*) AS complaints" if is_share else ""
    return (f"SELECT {dimension} AS {by}, {value}{extra} {FROM} WHERE {where} AND {dimension} IS NOT NULL "
            f"GROUP BY 1{having} ORDER BY {order}{f' LIMIT {top}' if top else ''}")


def _ranking(part: Part, kind: str, company: str) -> str | None:
    """The worst or safest companies, as terms.yaml ranks them, from company_severity."""
    s, terms = part.spec, part.spec.get("terms", [])
    rank = "worst_rank" if kind == "worst_companies" else "safest_rank"
    top = s.get("top") if isinstance(s.get("top"), int) and s.get("top") > 0 else DEFAULT_TOP
    if "big_banks" in terms or "credit_bureaus" in terms:  # a named group: rank its members, no minimum
        return _compare(part, kind, top if s.get("top") else 0)
    if "company_rate_minimum" not in terms:  # "Is A or B worse?": two names, which the plan can't hold
        return None
    window = s5.window(part.ask, terms)
    if s.get("product"):
        scope = f"cs.product = {_literal(s['product'])}"
    elif "no_product_named" in terms:
        scope = "cs.top_product"
    else:
        scope = "cs.product IS NULL"
    return (f"SELECT cs.product, cs.company_name, cs.high_pct, cs.medium_pct, cs.complaints FROM company_severity cs "
            f"WHERE cs.time_window = {_literal(window)} AND {scope} AND cs.{rank} <= {top} "
            f"ORDER BY cs.product, cs.{rank}")


def _compare(part: Part, kind: str, top: int) -> str:
    """A group of named companies (the big banks, the credit bureaus) ordered by their
    share of serious complaints, over all their complaints in the window."""
    where = _where(part, "", skip=("serious",))
    order = "high_pct DESC, medium_pct DESC" if kind == "worst_companies" else "high_pct, medium_pct"
    return ("SELECT c.company_name, 100.0 * count(*) FILTER (WHERE f.severity_tier = 'high') / count(*) AS high_pct, "
            "100.0 * count(*) FILTER (WHERE f.severity_tier = 'medium') / count(*) AS medium_pct, count(*) AS complaints "
            f"{FROM} WHERE {where} GROUP BY c.company_name ORDER BY {order}, complaints DESC, c.company_name"
            + (f" LIMIT {top}" if top else ""))


def _serious_issues(part: Part) -> str:
    """The most serious kinds of complaint, from serious_issues."""
    s, terms = part.spec, part.spec.get("terms", [])
    top = s.get("top") if isinstance(s.get("top"), int) and s.get("top") > 0 else DEFAULT_TOP
    scope = f"si.product = {_literal(s['product'])}" if s.get("product") else "si.product IS NULL"
    return (f"SELECT si.issue, si.sub_issue, si.complaints FROM serious_issues si "
            f"WHERE si.time_window = {_literal(s5.window(part.ask, terms))} AND {scope} AND si.rank <= {top} "
            "ORDER BY si.rank")


def _company_in(answer) -> str:
    """The company an earlier part's answer names: its first row's company_name."""
    if answer.error_type or not answer.rows:
        return ""
    names = [n.lower() for n in answer.columns]
    column = names.index("company_name") if "company_name" in names else names.index("company") if "company" in names else -1
    return str(answer.rows[0][column]) if column >= 0 else ""


def _literal(value) -> str:
    return "'" + str(value).replace("'", "''") + "'"


if __name__ == "__main__":
    import argparse

    from architecture import load
    from pipeline import datasets

    parser = argparse.ArgumentParser(description="Print the s6 plan and each part's SQL for a question.")
    parser.add_argument("question")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    args = parser.parse_args()
    plan, reply = plan_parts(args.question, load("s6_question_plan").database(datasets.get(args.dataset)))
    print(reply.text, "\n")
    for n, part in enumerate(plan.parts, 1):
        print(f"{n}. {part.ask}\n   {part.spec}\n   out of scope: {part.out_of_scope or '-'}\n   SQL: {part_sql(part, [])}")
    print("guesses:", plan.guesses)

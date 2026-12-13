"""s7 context: s6's plan, plus name matching (the RAG step).

s6 uses a company or issue the plan names only if the data holds it as written, so
"Wells Fargo" or "BofA" sent the part to the model. s7 matches such a name to the data's
own names, in this order, and uses the first that finds one:

  company  1. a short name from aliases.csv ("BofA", "Chase"), written for the 50 largest
              companies by complaint count, never from benchmark questions;
           2. the same name once the legal endings are taken off both
              ("Wells Fargo" = "WELLS FARGO & COMPANY");
           3. the first words of a name ("Navient" = "Navient Solutions, LLC.");
           4. a typo in the name or its first words: each word of 5 letters or more
              may be one letter off ("Wells Frago", "Capitol One").
              Jaro-Winkler similarity can't tell a typo from another name: "Acme
              Lending" scores 0.98 against "Ace Lending", as high as "Wells Frago"
              against "Wells Fargo".
           Several names fit: the one with the most complaints. None fits: the same
           again without ordinary words at the end ("Wells Fargo Bank").
  issue    the issue that shares the most of the words: at least two thirds of them
           ("charged fees" = "Charged upfront or unexpected fees"), among the issues
           filed about the part's product if it names one, else among all 126. Several
           fit: the closer one, then the one with the most complaints.

The best match is used, and the answer says which name it read the words as. A company
with no match still sends the part to the model; an issue with no match is dropped, and
the answer says so (decided 2026-12-06). A name made only of ordinary words ("banks",
"lenders") isn't a name, and is dropped.

The parts the model writes get the same help: a short name from the list found in the
question puts its real name into that part's prompt.

Print a plan with its matches from the project root (calls Ollama):
    uv run python -m architecture.s7_name_matching.context --dataset sample "How often did BofA give money back?"
"""

import csv
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from architecture.s1_clean_tables.context import assumptions  # noqa: F401  (a hook)
from architecture.s6_question_plan import context as s6
from query.executor import Database
from query.plan import Plan

validate = s6.validate
part_sql = s6.part_sql

ALIASES_CSV = Path(__file__).with_name("aliases.csv")
LEGAL_ENDINGS = {"inc", "incorporated", "llc", "lp", "llp", "ltd", "co", "corp", "corporation", "company", "na",
                 "holdings", "holding", "group", "plc", "the", "and"}
NOT_A_NAME = {"bank", "banks", "company", "companies", "lender", "lenders", "servicer", "servicers", "credit",
              "union", "unions", "firm", "firms", "card", "issuer", "issuers", "collector", "collectors", "debt",
              "agency", "agencies", "bureau", "bureaus", "mortgage", "loan", "loans", "student", "the", "a", "all",
              "other", "big", "large", "largest", "major", "provider", "providers", "financial", "institution",
              "institutions", "account", "checking", "saving", "savings"}
ISSUE_STOP = {"a", "an", "the", "of", "to", "for", "on", "in", "and", "or", "with", "about", "my", "your", "their",
              "i", "me", "they", "it", "was", "were", "is", "are", "be", "been", "by", "from", "at", "as", "that",
              "this", "complaint", "complaints", "problem", "problems", "issue", "issues", "people", "consumer",
              "consumers", "company", "companies", "customer", "customers"}
ISSUE_MIN = 2 / 3


@dataclass(frozen=True)
class Found:
    name: str
    how: str  # "a short name", "its name", "the start of its name", "the closest name"


def norm(name: str) -> tuple[str, ...]:
    """A company name's words without punctuation and legal endings: "WELLS FARGO & COMPANY" -> ("wells", "fargo")."""
    text = re.sub(r"[.']", "", name.lower()).replace("&", " and ")
    words = re.findall(r"[a-z0-9]+", text)
    out = []
    for n, word in enumerate(words):
        if word in LEGAL_ENDINGS or (word == "association" and n and words[n - 1] == "national"):
            continue
        if word == "national" and n + 1 < len(words) and words[n + 1] == "association":
            continue
        out.append(word)
    return tuple(out)


@lru_cache(maxsize=1)
def aliases() -> tuple[tuple[str, str], ...]:
    """aliases.csv: (short name, the company's name in the data)."""
    with ALIASES_CSV.open(encoding="utf-8", newline="") as f:
        return tuple((row["alias"].strip(), row["company_name"].strip()) for row in csv.DictReader(f))


class Matcher:
    """The data's company and issue names, with their complaint counts, for matching."""

    def __init__(self, db: Database):
        self.counts = dict(db.run("SELECT c.company_name, count(*) FROM fct_complaints f "
                                  "JOIN dim_company c USING (company_id) GROUP BY 1")[1])
        self.issues = {}  # product -> {issue: complaints}; "" -> every product
        for product, issue, complaints in db.run(
                "SELECT p.product, i.issue, count(*) FROM fct_complaints f JOIN dim_issue i USING (issue_id) "
                "LEFT JOIN dim_product p USING (product_id) WHERE i.issue IS NOT NULL GROUP BY ALL")[1]:
            self.issues.setdefault(product or "", {})[issue] = complaints
            every = self.issues.setdefault("*", {})
            every[issue] = every.get(issue, 0) + complaints
        self.aliases = {norm(a): c for a, c in aliases() if c in self.counts}
        self.short = {}
        for name in self.counts:
            self.short.setdefault(norm(name), []).append(name)

    def _most(self, names) -> str:
        return max(names, key=lambda n: (self.counts.get(n, 0), n))

    def company(self, said: str) -> Found | None:
        words = norm(said)
        if not words or set(words) <= NOT_A_NAME:
            return None
        found = self._company(words)
        while not found and words[-1] in NOT_A_NAME:  # "Wells Fargo Bank": try "Wells Fargo"
            words = words[:-1]
            found = self._company(words)
        return found

    def _company(self, words: tuple[str, ...]) -> Found | None:
        if words in self.aliases:
            return Found(self.aliases[words], "a short name")
        if words in self.short:
            return Found(self._most(self.short[words]), "its name")
        if len(words[0]) >= 3:
            starts = [n for short, names in self.short.items() if short[:len(words)] == words for n in names]
            if starts:
                return Found(self._most(starts), "the start of its name")
        close = [n for short, names in self.short.items() if _typo_of(words, short) for n in names]
        return Found(self._most(close), "the closest name") if close else None

    def issue(self, said: str, product: str = "") -> str | None:
        """The issue the words name, among the issues filed about `product` if one is given."""
        wanted = {_stem(w) for w in s6._words(said)} - {_stem(w) for w in ISSUE_STOP}
        if not wanted:
            return None
        best = None
        for issue, complaints in self.issues.get(product or "*", {}).items():
            has = {_stem(w) for w in s6._words(issue)} - {_stem(w) for w in ISSUE_STOP}
            shared = len(wanted & has)
            if shared / len(wanted) < ISSUE_MIN:
                continue
            key = (shared / len(wanted), shared / len(wanted | has), complaints, issue)
            best = max(best, key) if best else key
        return best[3] if best else None


def _typo_of(words: tuple[str, ...], name: tuple[str, ...]) -> bool:
    """Whether `words` is `name`, or its first words, with a typo: each word equal or, for
    a word of 5 letters or more, one letter off (missing, extra, wrong or two swapped); or
    the same letters with the spaces moved ("pay pal"). A short word must be exact: "Acme"
    is not "Ace"."""
    if "".join(words) == "".join(name):
        return True
    return len(words) <= len(name) and all(
        a == b or (min(len(a), len(b)) >= 5 and _one_edit(a, b)) for a, b in zip(words, name))


def _one_edit(a: str, b: str) -> bool:
    """At most one letter missing, extra, wrong, or two next to each other swapped."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) <= 1 or (len(diff) == 2 and diff[1] == diff[0] + 1
                                  and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    short, long = sorted((a, b), key=len)
    return any(long[:i] + long[i + 1:] == short for i in range(len(long)))


def _stem(word: str) -> str:
    """Words with one root compare equal: "charged", "charges" -> "charg"."""
    return word[:5] if len(word) > 5 else word


@lru_cache(maxsize=4)
def matcher(db_path: str, schemas: tuple[str, ...]) -> Matcher:
    return Matcher(Database(Path(db_path), schemas))


def plan_parts(question: str, db: Database, model: str | None = None, examples: str = ""):
    """s6's plan, with each company and issue it couldn't find matched to the data's names."""
    plan, reply = s6.plan_parts(question, db, model, examples)
    try:
        raw_parts = json.loads(reply.text).get("parts") or []
    except (json.JSONDecodeError, AttributeError):
        raw_parts = []
    raws = {}
    for raw in raw_parts:
        if isinstance(raw, dict):
            raws.setdefault(s6._words(str(raw.get("question") or "").strip() or question), raw)
    names = matcher(str(db.path), tuple(db.schemas))
    notes: list[str] = []
    for part in plan.parts:
        match_names(part, raws.get(s6._words(part.ask), {}), names, notes)
    return Plan(plan.parts, plan.guesses, list(dict.fromkeys(notes))), reply


def match_names(part, raw: dict, names: Matcher, notes: list[str]) -> None:
    """Matches the part's names s6 couldn't find; what's left still sends the part to the model."""
    spec, left = part.spec, []
    for entry in spec.get("not_in_data") or []:
        field = entry.split()[0]
        said = str(raw.get(field) or "").strip()
        if field == "company":
            found = names.company(said)
            if found:
                spec["company"] = found.name
                notes.append(f'"{said}" read as the company {found.name} (by {found.how}).')
            elif set(norm(said)) <= NOT_A_NAME:
                spec.setdefault("dropped", []).append(entry)
            else:
                left.append(entry)
        elif field == "issue":
            found = names.issue(said, spec.get("product") or "")
            if found:
                spec["issue"] = found
                notes.append(f'"{said}" read as the issue "{found}".')
            else:
                spec.setdefault("dropped", []).append(entry)
                notes.append(f'"{said}" matches no issue in the data, so it was left out.')
        else:
            left.append(entry)
    if left:
        spec["not_in_data"] = left
    else:
        spec.pop("not_in_data", None)
    if spec.get("dropped") == []:
        spec.pop("dropped")


def names_section(question: str) -> str:
    """The real names of the short names the question uses, for the parts the model writes."""
    found = {a: c for a, c in aliases() if re.search(rf"(?<![\w&]){re.escape(a)}(?![\w&])", question)}  # case kept: not the verb "discover"
    found = {a: c for a, c in found.items() if not any(a != b and a in b for b in found)}  # "Chase" inside "JPMorgan Chase"
    if not found:
        return ""
    lines = ["-- Company names in the question, as the data writes them:"]
    lines += [f"--   \"{a}\" is c.company_name = '{c.replace(chr(39), chr(39) * 2)}'" for a, c in found.items()]
    return "\n".join(lines)


def build_context(question: str, db: Database) -> str:
    """s6's (s5's) context, plus the real names of the short names the question uses."""
    extra = names_section(question)
    return s6.build_context(question, db) + (f"\n\n{extra}" if extra else "")


if __name__ == "__main__":
    import argparse

    from architecture import load
    from pipeline import datasets

    parser = argparse.ArgumentParser(description="Print the s7 plan, its matched names and each part's SQL.")
    parser.add_argument("question")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    args = parser.parse_args()
    plan, reply = plan_parts(args.question, load("s7_name_matching").database(datasets.get(args.dataset)))
    for n, part in enumerate(plan.parts, 1):
        print(f"{n}. {part.ask}\n   {part.spec}\n   SQL: {part_sql(part, [])}")
    print("notes:", plan.notes, "\nguesses:", plan.guesses)

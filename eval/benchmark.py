"""The benchmark's test cases and their frozen answers, shared by every runner.

A case is a question plus gold SQL written against the untouched raw_complaints table
(eval/cases.yaml). A question that asks several things at once has several parts, each
with its own gold SQL, and passes only when every part is answered. Gold SQL may also read
the approved business definitions (schema `definitions`, loaded from definitions/*.csv):
that is how "how many serious complaints...?" gets one right answer.

Each part's answer is its gold SQL's result on one dataset, computed once by freeze.py
and stored in eval/answers/<dataset>.json together with:

    the dataset fingerprint       the answers only count for exactly that data
    the definitions fingerprint   ... and exactly those definitions
    each gold SQL's hash          an edited case has no answer until it is frozen again

load_answers() refuses (with the command that fixes it) any mismatch, so a score is
always against the right truth. Gold SQL never sees an architecture's tables: the same
truth applies to every architecture, whatever it does to the data.
"""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import yaml

from pipeline import build, definitions
from pipeline.datasets import Dataset
from query.executor import Database

EVAL_DIR = Path(__file__).resolve().parent
CASES_PATH = EVAL_DIR / "cases.yaml"
ANSWERS_DIR = EVAL_DIR / "answers"
TERMS_PATH = definitions.DEFINITIONS_DIR / "terms.yaml"

# Every tag a case may carry; the report breaks accuracy down by these.
CATEGORIES = {
    "count": "how many rows match",
    "filter": "conditions on category columns",
    "group_by": "a breakdown into groups",
    "ranking": "top-N, most or least",
    "rate": "a percentage or share",
    "average": "averages, medians, per-day or per-company figures",
    "time": "dates stored as text: years, months, ranges, weekdays",
    "date_math": "days between two text dates, including impossible ones",
    "renamed_category": "products, sub-products or issues CFPB renamed in 2017 and 2023",
    "boolean_text": "yes/no stored as text ('Timely response?')",
    "multi_value": "a comma-separated list in one column (Tags)",
    "missing_values": "blank or NULL fields",
    "location": "state codes, spelled-out territories, military codes, masked ZIPs",
    "company_name": "matching companies by their legal names",
    "business_metric": "a business definition the question doesn't spell out (closed, relief, ...)",
    "external_knowledge": "needs facts not in the data (e.g. Census regions)",
    "judgment": "a judgment the data doesn't make by itself: serious complaints, the worst or safest companies",
    "multi_part": "asks several things at once; it passes only when every part is answered",
    "dependent_part": "a later part depends on an earlier part's answer (that state's, that company's ...)",
}

# The question sets; the report shows accuracy on each.
SUITES = {
    "messy_data": "one question each about a mess in the data (the first 100)",
    "real_users": "questions worded the way people ask them: nicknames, 'last year', judgment words, several parts",
}
DEFAULT_SUITE = "messy_data"


class BenchmarkError(Exception):
    """The cases or answers can't be used as they are; the message says how to fix it."""


@dataclass(frozen=True)
class Part:
    key: str               # its answer's key: the case id, or "<case id>.<n>" when the case has several parts
    ask: str               # what this part asks, spelled out (the question itself for a one-part case)
    gold_sql: str
    ordered: bool = False  # True: row order is part of the answer

    @property
    def gold_sha(self) -> str:
        return hashlib.sha256(" ".join(self.gold_sql.split()).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Case:
    id: str
    question: str
    categories: tuple[str, ...]
    parts: tuple[Part, ...]        # one for most cases; several when the question asks several things
    suite: str = DEFAULT_SUITE
    needs: tuple[str, ...] = ()    # terms of definitions/terms.yaml whose meaning the gold SQL follows
    notes: str = ""                # how the gold SQL decides what the question means

    @property
    def multi_part(self) -> bool:
        return len(self.parts) > 1


@dataclass
class Answer:
    columns: list[str]
    rows: list[list]
    gold_sha: str
    ordered: bool = False


@dataclass
class Answers:
    dataset: str
    dataset_fingerprint: str
    definitions_fingerprint: str
    frozen_at: str
    by_part: dict[str, Answer] = field(default_factory=dict)  # by Part.key


def load_terms(path: Path = TERMS_PATH) -> dict[str, dict]:
    """The vague words the questions use, each with its one written-down meaning."""
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def load_cases(path: Path = CASES_PATH, terms_path: Path = TERMS_PATH) -> list[Case]:
    """Reads and validates cases.yaml. Raises BenchmarkError on a malformed case."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    terms = load_terms(terms_path)
    cases, seen = [], set()
    for item in raw:
        case_id = str(item.get("id", "?"))

        def fail(problem: str):
            raise BenchmarkError(f"{path.name}: {case_id} {problem}")

        missing = [k for k in ("id", "question", "categories") if not item.get(k)]
        if missing:
            fail(f"is missing {', '.join(missing)}")
        if case_id in seen:
            fail("is a duplicate id")
        seen.add(case_id)
        categories = tuple(item["categories"])
        unknown = set(categories) - CATEGORIES.keys()
        if unknown:
            fail(f"has unknown categories {sorted(unknown)}; known: {', '.join(CATEGORIES)}")
        suite = item.get("suite", DEFAULT_SUITE)
        if suite not in SUITES:
            fail(f"has unknown suite {suite!r}; known: {', '.join(SUITES)}")
        needs = tuple(item.get("needs") or ())
        undefined = [t for t in needs if t not in terms]
        if undefined:
            fail(f"needs terms that {terms_path.name} doesn't define: {', '.join(undefined)}")
        question = " ".join(str(item["question"]).split())
        parts = _parts(item, case_id, question, fail)
        if len(parts) > 1 and "multi_part" not in categories:
            fail("has several parts but not the category multi_part")
        if len(parts) == 1 and {"multi_part", "dependent_part"} & set(categories):
            fail("has one part but the category multi_part or dependent_part")
        cases.append(Case(
            id=case_id,
            question=question,
            categories=categories,
            parts=parts,
            suite=suite,
            needs=needs,
            notes=" ".join(str(item.get("notes", "")).split()),
        ))
    return cases


def _parts(item: dict, case_id: str, question: str, fail) -> tuple[Part, ...]:
    """A case has either gold_sql (one part) or parts (two or more, each with ask and gold_sql)."""
    if ("gold_sql" in item) == ("parts" in item):
        fail("needs either gold_sql or parts (two or more), not both or neither")
    if "gold_sql" in item:
        if not item["gold_sql"]:
            fail("has an empty gold_sql")
        return (Part(case_id, question, _sql(item["gold_sql"]), bool(item.get("ordered", False))),)
    if "ordered" in item:
        fail("has parts, so `ordered` goes on the part it applies to")
    raw_parts = item["parts"] or []
    if len(raw_parts) < 2:
        fail("has fewer than two parts: use gold_sql")
    parts = []
    for n, part in enumerate(raw_parts, 1):
        missing = [k for k in ("ask", "gold_sql") if not part.get(k)]
        if missing:
            fail(f"part {n} is missing {', '.join(missing)}")
        parts.append(Part(f"{case_id}.{n}", " ".join(str(part["ask"]).split()), _sql(part["gold_sql"]),
                          bool(part.get("ordered", False))))
    return tuple(parts)


def _sql(text) -> str:
    return str(text).strip().rstrip(";")


def all_parts(cases: list[Case]) -> list[Part]:
    return [part for case in cases for part in case.parts]


def cases_sha(cases: list[Case]) -> str:
    """Identifies the whole benchmark: every case's id, question and every part's gold SQL."""
    text = "\n".join(
        f"{c.id}\t{c.question}\t" + ";".join(f"{p.key}:{p.gold_sha}:{p.ordered}" for p in c.parts) for c in cases
    )
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def raw_database(dataset: Dataset) -> Database:
    """Where gold SQL runs: the untouched raw table (and, qualified by schema, the
    definitions), never an architecture's schema."""
    return Database(dataset.db_path, ("main",))


def answers_path(dataset: Dataset) -> Path:
    return ANSWERS_DIR / f"{dataset.name}.json"


def load_answers(dataset: Dataset, cases: list[Case]) -> Answers:
    """The frozen answers for `dataset`, checked against the loaded data, the loaded
    definitions and the cases.

    Raises BenchmarkError if the answers are missing, were frozen on different data or
    definitions, or don't cover every part of every case with its current gold SQL.
    """
    path = answers_path(dataset)
    freeze_cmd = f"uv run python eval/freeze.py --dataset {dataset.name}"
    load_cmd = f"uv run python -m pipeline --dataset {dataset.name}"
    if not path.exists():
        raise BenchmarkError(f"no frozen answers for dataset '{dataset.name}' ({path}). Freeze them: {freeze_cmd}")
    doc = json.loads(path.read_text(encoding="utf-8"))
    loaded = build.dataset_fingerprint(dataset)
    if loaded is None:
        raise BenchmarkError(f"dataset '{dataset.name}' isn't loaded. Load it: {load_cmd}")
    if doc["dataset_fingerprint"] != loaded:
        raise BenchmarkError(
            f"the answers in {path.name} were frozen on data {doc['dataset_fingerprint']}, but "
            f"{dataset.db_path.name} holds {loaded}. Scores would compare different data. Either load "
            f"the snapshot the answers came from, or (on purpose, for everyone) refreeze: {freeze_cmd} --force"
        )
    loaded_definitions = definitions.loaded_fingerprint(dataset)
    on_disk = definitions.fingerprint()
    if loaded_definitions != on_disk:
        raise BenchmarkError(
            f"the definitions loaded into {dataset.db_path.name} ({loaded_definitions or 'none'}) aren't the ones "
            f"in definitions/ ({on_disk}). Load them: {load_cmd}"
        )
    frozen_definitions = doc.get("definitions_fingerprint")
    if frozen_definitions != loaded_definitions:
        raise BenchmarkError(
            f"the answers in {path.name} were frozen with definitions {frozen_definitions or 'none'}, but "
            f"{dataset.db_path.name} holds definitions {loaded_definitions}. A changed definition changes the "
            f"truth, so (on purpose, for everyone) refreeze: {freeze_cmd} --force"
        )
    answers = Answers(doc["dataset"], doc["dataset_fingerprint"], frozen_definitions, doc["frozen_at"],
                      {key: Answer(**a) for key, a in doc["answers"].items()})
    stale = [p.key for p in all_parts(cases)
             if p.key not in answers.by_part or answers.by_part[p.key].gold_sha != p.gold_sha]
    if stale:
        raise BenchmarkError(f"{len(stale)} question part(s) have no answer for their current gold SQL "
                             f"({', '.join(stale[:8])}{', ...' if len(stale) > 8 else ''}). Freeze them: {freeze_cmd}")
    return answers


def save_answers(dataset: Dataset, fingerprint: str, definitions_fingerprint: str, by_part: dict[str, Answer]) -> Path:
    path = answers_path(dataset)
    path.parent.mkdir(exist_ok=True)
    doc = {
        "dataset": dataset.name,
        "dataset_fingerprint": fingerprint,
        "definitions_fingerprint": definitions_fingerprint,
        "frozen_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "note": "Generated by eval/freeze.py from eval/cases.yaml and definitions/. Do not edit by hand. "
                "Keys are case ids, or <case id>.<part> for a question with several parts.",
        "answers": {key: _stable(a) for key, a in sorted(by_part.items(), key=lambda item: _key_order(item[0]))},
    }
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _stable(answer: Answer) -> dict:
    """The answer as stored, with unordered rows sorted: DuckDB returns GROUP BY rows in a
    varying order, and a refreeze of the same truth should write the same file."""
    if answer.ordered:
        return vars(answer)
    return {**vars(answer), "rows": sorted(answer.rows, key=lambda row: json.dumps(row, ensure_ascii=False))}


def _key_order(key: str) -> tuple:
    """q137.2 after q137.1 and before q138; q010 after q009 (ids are zero-padded)."""
    case_id, _, part = key.partition(".")
    return case_id, int(part or 0)

"""Smoke checks for the benchmark: is everything wired up and trustworthy? Not a score.

The research numbers come from eval/run.py; these tests only fail when something is
broken, so CI goes red for a broken system, never for a low score:

    - every case is well formed and its gold SQL only reads the raw table and the definitions;
    - the frozen answers belong to the loaded data and definitions and cover every part of every case;
    - every gold SQL still reproduces its frozen answer (the scorer agrees with itself);
    - every architecture loads, its tables are built, and its context renders;
    - every architecture answers a few questions end to end without crashing (needs Ollama).

Run from the project root on the dataset you loaded (CI uses sample):
    CFPB_DATASET=sample uv run pytest eval -s
"""

import pytest
import sqlglot
from sqlglot import exp

import benchmark
import score

import architecture
from pipeline import build, datasets, definitions
from query.ask import ask

SMOKE_CASES = 3  # end-to-end questions per architecture

DATASET = datasets.get()
CASES = benchmark.load_cases()


def test_cases_are_well_formed():
    readable = {("", "raw_complaints"), ("main", "raw_complaints")} | {(definitions.SCHEMA, t) for t in definitions.tables()}
    for part in benchmark.all_parts(CASES):
        tree = sqlglot.parse_one(part.gold_sql, read="duckdb")
        assert isinstance(tree, exp.Query), f"{part.key}: gold SQL must be a read query"
        ctes = {c.alias_or_name for c in tree.find_all(exp.CTE)}
        tables = {(t.db, t.name) for t in tree.find_all(exp.Table) if t.db or t.name not in ctes}
        assert tables <= readable, (f"{part.key}: gold SQL may read only raw_complaints and the definitions "
                                    f"tables, not {sorted('.'.join(filter(None, t)) for t in tables - readable)}")


def test_answers_are_frozen_for_the_loaded_data():
    benchmark.load_answers(DATASET, CASES)  # raises with the fix if anything is off


def test_gold_sql_reproduces_frozen_answers():
    answers = benchmark.load_answers(DATASET, CASES)
    db = benchmark.raw_database(DATASET)
    for part in benchmark.all_parts(CASES):
        frozen = answers.by_part[part.key]
        columns, rows = db.run(part.gold_sql)
        match = score.compare(frozen.columns, frozen.rows, columns, rows, part.ordered)
        assert match.passed, f"{part.key}: gold SQL no longer matches its frozen answer ({match.detail})"


@pytest.mark.parametrize("name", architecture.names())
def test_architecture_is_built_and_renders_context(name):
    arch = architecture.load(name)
    if arch.table_owner is not None:
        assert build.is_current(arch.table_owner, DATASET), f"{arch.table_owner.name} isn't built: uv run python -m pipeline --dataset {DATASET.name}"
    db = arch.database(DATASET)
    assert arch.build_context(CASES[0].question, db).strip()
    assert arch.validate(db) == []


@pytest.mark.parametrize("name", architecture.names())
def test_architecture_answers_end_to_end(name):
    answers = benchmark.load_answers(DATASET, CASES)
    passed = 0
    for case in CASES[:SMOKE_CASES]:
        expected = [answers.by_part[part.key] for part in case.parts]
        answer = ask(case.question, name, DATASET.name, use_router=False,
                     max_rows=max(max(len(e.rows) for e in expected), 1), timeout_s=60)
        ok = answer.error_type is None and not answer.truncated and all(m.passed for m in score.compare_parts(
            [(e.columns, e.rows, p.ordered) for p, e in zip(case.parts, expected)], [(answer.columns, answer.rows)]))
        passed += ok
        print(f"\n{name} {case.id} {'PASS' if ok else 'FAIL ' + (answer.error_type or 'wrong_result')}: {answer.sql}")
    print(f"\n{name}: {passed}/{SMOKE_CASES} smoke questions right (a score, not a gate)")

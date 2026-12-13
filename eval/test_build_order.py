"""pipeline/build.py's build order: a dbt project is built after every project whose schema
it reads, so building one architecture on a machine where nothing is built yet works
(s9 uses s5's tables, and s5's dbt project reads s1's).

Runs without Ollama, data or dbt: it reads only the architecture folders.
"""

from types import SimpleNamespace

import pytest

import architecture
from pipeline import build


def names(owners):
    return [owner.name for owner in owners]


def test_s5_reads_s1_and_s1_reads_no_other_project():
    assert names(build.reads_from(architecture.load("s5_ready_tables"))) == ["s1_clean_tables"]
    assert names(build.reads_from(architecture.load("s1_clean_tables"))) == []


@pytest.mark.parametrize("name, expected", [
    ("s9_worked_examples", ["s1_clean_tables", "s5_ready_tables"]),  # uses s5's tables, which read s1's
    ("s5_ready_tables", ["s1_clean_tables", "s5_ready_tables"]),
    ("s2_semantic_layer", ["s1_clean_tables"]),                       # uses s1's tables
    ("s0_raw_schema", []),                                            # raw table only: nothing to build
])
def test_one_architecture_builds_what_it_needs_in_order(name, expected):
    assert names(build.build_order([architecture.load(name)])) == expected


def test_every_architecture_builds_each_project_once_after_the_ones_it_reads():
    order = names(build.build_order([architecture.load(name) for name in architecture.names()]))
    assert len(order) == len(set(order))
    for position, name in enumerate(order):
        for upstream in names(build.reads_from(architecture.load(name))):
            assert upstream in order[:position], f"{name} is built before {upstream}, which it reads"


def test_projects_that_read_each_other_are_refused(monkeypatch):
    a, b = SimpleNamespace(name="a"), SimpleNamespace(name="b")
    a.table_owner, b.table_owner = a, b
    monkeypatch.setattr(build, "reads_from", lambda owner: [b] if owner is a else [a])
    with pytest.raises(build.BuildError, match="a -> b -> a"):
        build.build_order([a])

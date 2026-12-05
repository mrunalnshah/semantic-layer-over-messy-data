"""Reads the semantic layer (dbt/models/semantic_layer.yml, next to this file) into plain Python objects.

This module owns the YAML format, so the context builder never parses YAML itself and
only sees tables, columns, metrics and glossary entries. `validate()` checks the file
against the built database: dbt tests check the data, but nothing in dbt checks that a
documented column still exists or that a metric's SQL still runs.

The pipeline runs validate() after every build of this architecture (context.py's
validate hook). To check by hand, from the project root:
    uv run python -m architecture.s1_clean_tables.semantic_layer --dataset sample
"""

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

SEMANTIC_LAYER_PATH = Path(__file__).resolve().parent / "dbt" / "models" / "semantic_layer.yml"

_REF = re.compile(r"""ref\(\s*['"]([^'"]+)['"]\s*\)""")


@dataclass
class Column:
    name: str
    description: str = ""
    values: list[str] = field(default_factory=list)     # every allowed value (from allowed_values tests)
    examples: list[str] = field(default_factory=list)   # a few typical values, when there are too many to list
    primary_key: bool = False                           # the table's first column with unique + not_null tests
    unique: bool = False                                # other columns with unique + not_null tests
    references: tuple[str, str] | None = None           # (table, column), from a relationships test


@dataclass
class Table:
    name: str
    description: str = ""
    columns: list[Column] = field(default_factory=list)


@dataclass
class Metric:
    name: str
    label: str
    description: str
    sql: str                                             # an aggregate expression over fct_complaints


@dataclass
class GlossaryEntry:
    term: str
    meaning: str


@dataclass
class SemanticLayer:
    about: str
    tables: list[Table]
    metrics: list[Metric]
    glossary: list[GlossaryEntry]


def load(path: Path = SEMANTIC_LAYER_PATH) -> SemanticLayer:
    """Parses the semantic layer file. Raises FileNotFoundError or yaml.YAMLError if it can't be read."""
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    about, tables, metrics, glossary = "", [], [], []
    for model in doc.get("models", []):
        meta = (model.get("config") or {}).get("meta") or {}
        about = about or _clean(meta.get("about", ""))
        metrics += [Metric(m["name"], m.get("label", m["name"]), _clean(m.get("description", "")), _clean(m["sql"]))
                    for m in meta.get("metrics", [])]
        glossary += [GlossaryEntry(_clean(g["term"]), _clean(g["meaning"])) for g in meta.get("glossary", [])]
        columns = [_column(c) for c in model.get("columns", [])]
        keys = [c for c in columns if c.unique]
        if keys:  # the first unique, non-null column is the primary key; any others stay UNIQUE
            keys[0].primary_key, keys[0].unique = True, False
        tables.append(Table(model["name"], _clean(model.get("description", "")), columns))
    return SemanticLayer(about, tables, metrics, glossary)


def validate(layer: SemanticLayer, db) -> list[str]:
    """Returns every problem found (empty list = all good).

    `db` is the built database as this architecture sees it (a query.executor.Database).
    Checks that each documented table and column exists, each relationship points to a
    documented table, and each metric's SQL runs against fct_complaints.
    """
    problems = []
    actual = {table: set(columns) for table, columns in db.tables().items()}
    documented = {t.name for t in layer.tables}
    for table in layer.tables:
        if table.name not in actual:
            problems.append(f"table {table.name} is documented but not in the database (did dbt build run?)")
            continue
        for column in table.columns:
            if column.name not in actual[table.name]:
                problems.append(f"column {table.name}.{column.name} is documented but not in the database")
            if column.references and column.references[0] not in documented:
                problems.append(f"{table.name}.{column.name} references undocumented table {column.references[0]}")
        undocumented = actual[table.name] - {c.name for c in table.columns}
        if undocumented:
            problems.append(f"{table.name} has undocumented columns: {', '.join(sorted(undocumented))}")
    for metric in layer.metrics:
        try:
            db.run(f"SELECT {metric.sql} AS {metric.name} FROM fct_complaints")
        except Exception as error:  # any failure means the metric definition is broken
            problems.append(f"metric {metric.name} doesn't run: {error}")
    return problems


def _column(raw: dict) -> Column:
    """One column entry, with its tests turned into values, keys and references."""
    column = Column(raw["name"], _clean(raw.get("description", "")))
    column.examples = [str(v) for v in ((raw.get("config") or {}).get("meta") or {}).get("examples", [])]
    test_names = set()
    for test in raw.get("data_tests", []) or raw.get("tests", []):
        if isinstance(test, str):
            test_names.add(test)
            continue
        name, spec = next(iter(test.items()))
        test_names.add(name)
        args = (spec or {}).get("arguments", spec) or {}   # dbt 1.10+ nests test arguments under `arguments:`
        if name in ("allowed_values", "accepted_values"):
            column.values = [str(v) for v in args.get("values", [])]
        elif name == "relationships":
            match = _REF.search(str(args.get("to", "")))
            if match:
                column.references = (match.group(1), args.get("field", column.name))
    column.unique = {"unique", "not_null"} <= test_names  # load() promotes the first one to primary key
    return column


def _clean(text) -> str:
    """Collapses YAML folded-text whitespace into single spaces."""
    return " ".join(str(text).split())


if __name__ == "__main__":
    import argparse

    from architecture import load as load_architecture
    from pipeline import datasets

    parser = argparse.ArgumentParser(description="Check the semantic layer against a built dataset.")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    args = parser.parse_args()
    database = load_architecture("s1_clean_tables").database(datasets.get(args.dataset))
    layer = load()
    found = validate(layer, database)
    print(f"{len(layer.tables)} tables, {sum(len(t.columns) for t in layer.tables)} columns, "
          f"{len(layer.metrics)} metrics, {len(layer.glossary)} glossary entries")
    for problem in found:
        print("  PROBLEM:", problem)
    print("Semantic layer OK" if not found else f"{len(found)} problem(s)")
    sys.exit(1 if found else 0)

"""Context builder: picks what the LLM is told about the data for a given question.

This is the only module that differs between setups. Keeping everything else fixed
(model, prompt, questions) is what makes the comparison fair. The setup comes from the
SETUP environment variable:

    raw       C1 baseline: CREATE TABLE for raw_complaints, the untouched wide CSV table.
    clean     C2 cleaning only: CREATE TABLE for the five star-schema tables, with primary
              and foreign keys, but no descriptions, allowed values, metrics or glossary.
    semantic  C3 (default): the same tables plus the whole semantic layer: table and column
              descriptions, allowed values, examples, metrics as SQL, and a glossary.

Column types always come from the live database (DESCRIBE), so the context can't drift
from what the SQL will run against. Table and column names, keys and meanings come from
the semantic layer file, read through pipeline.semantic_layer.

Try it from the project root:
    SETUP=raw uv run python -m query.context_builder
    uv run python -m query.context_builder              # semantic
"""

import os

from pipeline import semantic_layer
from query import executor

SETUPS = ("raw", "clean", "semantic")
DEFAULT_SETUP = "semantic"


def current_setup() -> str:
    """The setup named by $SETUP (default "semantic"). Raises ValueError for an unknown name."""
    setup = os.environ.get("SETUP", DEFAULT_SETUP).strip().lower()
    if setup not in SETUPS:
        raise ValueError(f"SETUP must be one of {', '.join(SETUPS)}, not {setup!r}")
    return setup


def build_context(question: str, route: str) -> str:
    """Returns the context for `question` as prompt text, for the current setup.

    `question` and `route` are not used yet: every question gets the whole context for
    its setup. They are the inputs for experiment M1 (send only the tables and metrics
    relevant to the question).
    """
    setup = current_setup()
    if setup == "raw":
        return _create_table("raw_complaints", [(name, col_type, None) for name, col_type in _describe("raw_complaints")])
    layer = semantic_layer.load()
    with_meaning = setup == "semantic"
    parts = [f"-- {layer.about}"] if with_meaning and layer.about else []
    for table in layer.tables:
        documented = {c.name: c for c in table.columns}
        columns = [(name, col_type, documented.get(name)) for name, col_type in _describe(table.name)]
        header = f"-- {table.name}: {table.description}" if with_meaning and table.description else ""
        parts.append((header + "\n" if header else "") + _create_table(table.name, columns, with_meaning))
    if with_meaning:
        parts.append(_metrics_section(layer.metrics))
        parts.append(_glossary_section(layer.glossary))
    return "\n\n".join(p for p in parts if p)


def _describe(table: str) -> list[tuple[str, str]]:
    """(column name, type) for each column of `table`, in table order."""
    _, rows = executor.run(f'DESCRIBE "{table}"')
    return [(row[0], row[1]) for row in rows]


def _create_table(table: str, columns: list, with_meaning: bool = False) -> str:
    """A CREATE TABLE statement. Keys come from the semantic layer when a column is
    documented; descriptions, values and examples are added as comments only `with_meaning`.
    Names are quoted when needed: the raw ones contain spaces and question marks."""
    lines = []
    for name, col_type, column in columns:
        line = f"  {_quote(name)} {col_type}"
        if column is not None and column.primary_key:
            line += " PRIMARY KEY"
        elif column is not None and column.unique:
            line += " UNIQUE"
        if column is not None and column.references:
            ref_table, ref_column = column.references
            line += f" REFERENCES {ref_table}({ref_column})"
        lines.append((line, _column_comment(column) if with_meaning and column is not None else ""))
    rendered = []
    for i, (line, comment) in enumerate(lines):
        comma = "," if i < len(lines) - 1 else ""   # the comma goes before the comment, not inside it
        rendered.append(line + comma + (f"  -- {comment}" if comment else ""))
    return f"CREATE TABLE {table} (\n" + "\n".join(rendered) + "\n);"


def _column_comment(column: semantic_layer.Column) -> str:
    """One-line comment: description, then the allowed values or a few examples."""
    comment = column.description
    if column.values:
        comment += " Values: " + ", ".join(_literal(v) for v in column.values) + "."
    elif column.examples:
        comment += " e.g. " + ", ".join(_literal(v) for v in column.examples) + "."
    return comment.strip()


def _metrics_section(metrics: list[semantic_layer.Metric]) -> str:
    """The metrics as SQL the model can paste into a query."""
    if not metrics:
        return ""
    lines = [
        "-- Metrics: use these exact SQL expressions for these measures.",
        "-- SELECT <expression> FROM fct_complaints [JOIN dimension tables] [WHERE ...] [GROUP BY ...]",
        "-- Rates are fractions between 0 and 1.",
    ]
    lines += [f"-- {m.name}: {m.description}\n--   {m.sql}" for m in metrics]
    return "\n".join(lines)


def _glossary_section(glossary: list[semantic_layer.GlossaryEntry]) -> str:
    """Business words and how to express them in this schema."""
    if not glossary:
        return ""
    return "\n".join(["-- Glossary:"] + [f"-- {g.term}: {g.meaning}" for g in glossary])


def _quote(name: str) -> str:
    """The name as a SQL identifier, double-quoted only if it isn't a plain lowercase word."""
    return name if name.isidentifier() and name == name.lower() else '"' + name.replace('"', '""') + '"'


def _literal(value: str) -> str:
    """The value as a SQL string literal."""
    return "'" + value.replace("'", "''") + "'"


if __name__ == "__main__":
    print(build_context("", "sql"))

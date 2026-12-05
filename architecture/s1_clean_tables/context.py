"""s1 context: the clean star schema's tables, with names, types and keys only.

What the LLM sees: CREATE TABLE statements for the five tables listed in
dbt/models/semantic_layer.yml (fct_complaints and four dimensions), with PRIMARY KEY and
REFERENCES taken from the file's tests, but none of its meaning: no descriptions, allowed
values, metrics or glossary. That isolates what cleaning and modeling alone are worth.

s2_semantic_layer reuses render() with with_meaning=True to add the whole semantic layer.
Column types always come from the live database (DESCRIBE), so the context can't drift
from what the SQL will run against.

Print it from the project root:
    uv run python -m architecture.s1_clean_tables.context --dataset sample
"""

import re

from architecture.s1_clean_tables import semantic_layer


def build_context(question: str, db) -> str:
    """The clean tables, names and keys only. `question` is not used: every question gets
    the whole schema (sending only the relevant tables is a separate experiment)."""
    return render(db, with_meaning=False)


def validate(db) -> list[str]:
    """Checks the semantic layer file against the freshly built tables."""
    return semantic_layer.validate(semantic_layer.load(), db)


def assumptions(sql: str) -> list[str]:
    """Product and issue names in the dimensions are mapped to CFPB's current categories."""
    if re.search(r"\bdim_product\b|\bdim_issue\b", sql.lower()):
        return [
            "Product and issue names are CFPB's current categories; names used before the 2017 "
            "and 2023 renames were mapped to them, so all years are included."
        ]
    return []


def render(db, with_meaning: bool) -> str:
    """CREATE TABLE statements for every table in the semantic layer file.

    with_meaning adds the file's meaning: an "about" line, table and column descriptions,
    allowed values or examples, the metrics as SQL, and the glossary.
    """
    layer = semantic_layer.load()
    parts = [f"-- {layer.about}"] if with_meaning and layer.about else []
    for table in layer.tables:
        documented = {c.name: c for c in table.columns}
        columns = [(name, col_type, documented.get(name)) for name, col_type in db.describe(table.name)]
        header = f"-- {table.name}: {table.description}" if with_meaning and table.description else ""
        parts.append((header + "\n" if header else "") + _create_table(table.name, columns, with_meaning))
    if with_meaning:
        parts.append(_metrics_section(layer.metrics))
        parts.append(_glossary_section(layer.glossary))
    return "\n\n".join(p for p in parts if p)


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
    import argparse

    from architecture import load
    from pipeline import datasets

    parser = argparse.ArgumentParser(description="Print the s1 context.")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    print(build_context("", load("s1_clean_tables").database(datasets.get(parser.parse_args().dataset))))

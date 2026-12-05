"""Executor: runs SQL against one dataset's DuckDB file, as one architecture sees it.

A `Database` is a DuckDB file plus a search path: the schemas whose tables an
architecture's SQL may name without qualification. The raw-schema baseline sees `main`
(raw_complaints); an architecture with its own dbt models sees its own schema.

Every query opens a fresh read-only connection, so generated SQL can never change the
data, and dbt can rebuild the database whenever no query is running. A query can be given
a time limit: on 19.6M rows a careless cross join would otherwise run for hours.
"""

import threading
from dataclasses import dataclass
from pathlib import Path

import duckdb


class QueryTimeout(Exception):
    """The query ran longer than its time limit and was stopped."""


@dataclass(frozen=True)
class Database:
    path: Path
    schemas: tuple[str, ...] = ("main",)  # search path: unqualified names resolve here, first match wins

    def run(self, sql: str, max_rows: int | None = None, timeout_s: float | None = None) -> tuple[list[str], list[tuple]]:
        """Runs one query and returns (column names, rows).

        With `max_rows`, returns at most max_rows + 1 rows: one extra, so the caller can
        tell the result was cut off. With `timeout_s`, raises QueryTimeout if the query
        takes longer. Raises duckdb.Error if the query fails, and duckdb.IOException if
        the database file is missing.
        """
        if not self.path.exists():
            raise duckdb.IOException(f"{self.path} not found; build it with: uv run python -m pipeline")
        with duckdb.connect(str(self.path), read_only=True) as con:
            con.execute("SET search_path = " + _literal(",".join(self.schemas)))
            timer = threading.Timer(timeout_s, con.interrupt) if timeout_s else None
            if timer:
                timer.start()
            try:
                result = con.execute(sql)
                columns = [column[0] for column in result.description]
                rows = result.fetchall() if max_rows is None else result.fetchmany(max_rows + 1)
            except duckdb.InterruptException as error:
                raise QueryTimeout(f"query stopped after {timeout_s:g} s") from error
            finally:
                if timer:
                    timer.cancel()
            return columns, rows

    def tables(self) -> dict[str, dict[str, str]]:
        """{table: {column: type}} for every table and view on the search path.

        Earlier schemas win when two hold a table of the same name, as in DuckDB itself.
        """
        _, rows = self.run(
            "SELECT table_schema, table_name, column_name, data_type FROM information_schema.columns "
            "ORDER BY table_schema, table_name, ordinal_position"
        )
        found: dict[str, dict[str, dict[str, str]]] = {}
        for schema, table, column, data_type in rows:
            found.setdefault(schema, {}).setdefault(table, {})[column] = data_type
        visible: dict[str, dict[str, str]] = {}
        for schema in reversed(self.schemas):
            visible.update(found.get(schema, {}))
        return visible

    def describe(self, table: str) -> list[tuple[str, str]]:
        """(column name, type) for each column of `table`, in table order."""
        _, rows = self.run(f'DESCRIBE "{table}"')
        return [(row[0], row[1]) for row in rows]


def _literal(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"

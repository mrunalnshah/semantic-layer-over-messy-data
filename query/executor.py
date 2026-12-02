"""Executor: runs SQL against the DuckDB file and returns the result.

Every call opens a fresh read-only connection, so generated SQL can never change the
data, and dbt can rebuild the database whenever no query is running.
"""

import duckdb

from pipeline.load import DB_PATH


def run(sql: str, max_rows: int | None = None) -> tuple[list[str], list[tuple]]:
    """Runs one query and returns (column names, rows). Raises duckdb.Error if it fails.

    With `max_rows`, returns at most max_rows + 1 rows: one extra, so the caller can tell
    the result was cut off. The chat path sets it, because a `SELECT *` over a
    million-row table would otherwise be pulled into memory just to show 20 rows; the
    evals leave it unset, because scoring compares whole results.
    """
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        result = con.execute(sql)
        columns = [column[0] for column in result.description]
        rows = result.fetchall() if max_rows is None else result.fetchmany(max_rows + 1)
        return columns, rows

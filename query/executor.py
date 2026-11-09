"""Executor: runs SQL against the DuckDB file and returns the result.

Every call opens a fresh read-only connection, so generated SQL can never change the
data, and dbt can rebuild the database whenever no query is running.
"""

import duckdb

from pipeline.load import DB_PATH


def run(sql: str) -> tuple[list[str], list[tuple]]:
    """Runs one query and returns (column names, rows). Raises duckdb.Error if it fails."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        result = con.execute(sql)
        return [column[0] for column in result.description], result.fetchall()
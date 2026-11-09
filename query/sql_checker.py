"""SQL checker: makes sure the SQL is one valid read-only query before DuckDB sees it.

Uses SQLGlot with the DuckDB dialect. The read-only connection in executor.py is the
real safety net; this check rejects bad SQL early, with a clear reason.
"""

import sqlglot
from sqlglot import exp


def check_sql(sql: str) -> str:
    """Returns `sql` if it is exactly one SELECT-style query.

    Raises a SQLGlot error if the SQL doesn't parse, and ValueError if it isn't exactly
    one read query. Returning the SQL leaves room to rewrite it here later (say, to fix
    the dialect) without changing callers.
    """
    statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    if len(statements) != 1:
        raise ValueError(f"expected one SQL statement, found {len(statements)}")
    if not isinstance(statements[0], exp.Query):
        raise ValueError(f"only read queries are allowed, not {statements[0].key.upper()}")
    return sql
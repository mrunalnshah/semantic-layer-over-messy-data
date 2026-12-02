"""SQL checker: makes sure the SQL is one valid read-only query over real tables and
columns before DuckDB sees it.

Uses SQLGlot with the DuckDB dialect. Checks, in order:
    1. it parses, as exactly one statement;
    2. that statement is a read query (SELECT, WITH ... SELECT, UNION, ...);
    3. every table it reads is a table in the database: no file readers such as
       read_csv('/etc/passwd'), and no made-up table names;
    4. every column it names exists in the tables it reads.

The read-only connection in executor.py is the real safety net; this check rejects bad
SQL early, with a clear reason that the evals can label (wrong table vs. wrong column).
"""

import sqlglot
from sqlglot import exp
from sqlglot.errors import OptimizeError
from sqlglot.optimizer.qualify import qualify

from query import executor


def check_sql(sql: str) -> str:
    """Returns `sql` if it passes every check above.

    Raises a SQLGlot ParseError if the SQL doesn't parse, and ValueError (with the reason)
    if it isn't one read query or names a table or column that doesn't exist. Returning
    the SQL leaves room to rewrite it here later (say, to fix the dialect) without
    changing callers.
    """
    statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    if len(statements) != 1:
        raise ValueError(f"expected one SQL statement, found {len(statements)}")
    query = statements[0]
    if not isinstance(query, exp.Query):
        raise ValueError(f"only read queries are allowed, not {query.key.upper()}")
    schema = _schema()
    _check_tables(query, schema)
    _check_columns(query, schema)
    return sql


def _schema() -> dict[str, dict[str, str]]:
    """{table: {column: type}} for every table and view in the database, read fresh each
    time so a dbt rebuild is picked up without restarting the app."""
    _, rows = executor.run(
        "SELECT table_name, column_name, data_type FROM information_schema.columns WHERE table_schema = 'main'"
    )
    schema: dict[str, dict[str, str]] = {}
    for table, column, data_type in rows:
        schema.setdefault(table.lower(), {})[column] = data_type
    return schema


def _check_tables(query: exp.Expression, schema: dict) -> None:
    """Raises ValueError if the query reads anything but database tables and its own CTEs."""
    ctes = {cte.alias_or_name.lower() for cte in query.find_all(exp.CTE)}
    for table in query.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            # A table function: read_csv(...), read_parquet(...), range(...), etc.
            raise ValueError(f"only database tables can be queried, not {table.this.sql('duckdb')}")
        name = table.name.lower()
        if name not in schema and name not in ctes:
            raise ValueError(f"table {table.name} does not exist")


def _check_columns(query: exp.Expression, schema: dict) -> None:
    """Raises ValueError if the query names a column none of its tables has.

    SQLGlot's qualifier resolves each column against the schema. Only its "could not be
    resolved" verdict is trusted: any other qualifier error is a gap in SQLGlot's DuckDB
    support, not proof the SQL is wrong, so the query goes on to DuckDB, which decides.
    """
    try:
        qualify(query.copy(), schema=schema, dialect="duckdb", validate_qualify_columns=True,
                quote_identifiers=False, identify=False)
    except OptimizeError as error:
        message = str(error)
        if "could not be resolved" in message or "Unknown column" in message:
            raise ValueError(f"unknown column: {message}") from None
    except Exception:  # noqa: BLE001 - qualifier bugs must not reject valid SQL
        pass

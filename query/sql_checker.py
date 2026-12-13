"""SQL checker: makes sure the SQL is one valid read-only query over real tables and
columns before DuckDB sees it.

Uses SQLGlot with the DuckDB dialect. Checks, in order:
    1. it parses, as exactly one statement;
    2. that statement is a read query (SELECT, WITH ... SELECT, UNION, ...);
    3. every table it reads is a table the architecture can see: no file readers such as
       read_csv('/etc/passwd'), no made-up table names, no other architecture's schema;
    4. every column it names exists in the tables it reads.

Each rejection carries a `kind`, so the benchmark can label why an answer failed. The
read-only connection in executor.py is the real safety net; this check rejects bad SQL
early, with a clear reason.
"""

import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import OptimizeError, ParseError, TokenError
from sqlglot.optimizer.qualify import qualify

from query.executor import Database

# Why SQL was rejected; the benchmark reports these names.
KINDS = ("no_sql", "parse_error", "not_one_statement", "not_read_query", "table_function", "unknown_table", "unknown_column")
TERMINAL_CODES = re.compile(r"\x1b\[[0-9;]*m")  # SQLGlot underlines the bad token with them; they'd garble reports


class SQLRejected(ValueError):
    """The SQL failed a check; `kind` is one of KINDS."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def check_sql(sql: str, db: Database) -> str:
    """Returns `sql` if it passes every check above, against the tables `db` can see.

    Raises SQLRejected (with its kind and reason) otherwise. Returning the SQL leaves room
    to rewrite it here later (say, to fix the dialect) without changing callers.
    """
    try:
        statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    except (ParseError, TokenError) as error:
        raise SQLRejected("parse_error", f"SQL doesn't parse: {TERMINAL_CODES.sub('', str(error))}") from None
    if len(statements) != 1:
        raise SQLRejected("not_one_statement", f"expected one SQL statement, found {len(statements)}")
    query = statements[0]
    if not isinstance(query, exp.Query):
        raise SQLRejected("not_read_query", f"only read queries are allowed, not {query.key.upper()}")
    schema = {table.lower(): columns for table, columns in db.tables().items()}  # fresh: picks up a rebuild
    _check_tables(query, schema, db.schemas)
    _check_columns(query, schema)
    return sql


def _check_tables(query: exp.Expression, schema: dict, schemas: tuple[str, ...]) -> None:
    """Rejects anything but visible database tables and the query's own CTEs."""
    ctes = {cte.alias_or_name.lower() for cte in query.find_all(exp.CTE)}
    allowed_schemas = {s.lower() for s in schemas}
    for table in query.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            # A table function: read_csv(...), read_parquet(...), range(...), etc.
            raise SQLRejected("table_function", f"only database tables can be queried, not {table.this.sql('duckdb')}")
        if table.db and table.db.lower() not in allowed_schemas:
            raise SQLRejected("unknown_table", f"table {table.sql('duckdb')} does not exist")
        name = table.name.lower()
        if name not in schema and name not in ctes:
            raise SQLRejected("unknown_table", f"table {table.name} does not exist")


def _check_columns(query: exp.Expression, schema: dict) -> None:
    """Rejects a query that names a column none of its tables has.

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
            raise SQLRejected("unknown_column", f"unknown column: {message}") from None
    except Exception:  # noqa: BLE001 - qualifier bugs must not reject valid SQL
        pass

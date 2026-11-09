"""What "correct" means, defined once for both evals (pytest and promptfoo).

Execution accuracy: the system's SQL is correct if it returns the same rows as the gold
SQL. Row order and column names don't matter; the values in each row, in order, do.
"""

from query.executor import run


def same_result(sql: str, gold_sql: str) -> bool:
    """True if `sql` returns exactly the rows `gold_sql` returns, in any order.

    SQL that fails to run is simply wrong. Gold SQL must run: if it fails, the benchmark
    itself is broken, so that error is raised instead of being scored.
    """
    expected = run(gold_sql)[1]
    try:
        actual = run(sql)[1]
    except Exception:
        return False
    return sorted(actual, key=repr) == sorted(expected, key=repr)


def get_assert(output: str, context: dict) -> bool:
    """promptfoo's entry point for a Python assertion; `output` is the SQL our system ran."""
    return same_result(output, context["vars"]["gold_sql"])
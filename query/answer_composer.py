"""Answer composer: turns a query result into the answer the user sees.

`Answer` is also what ask() returns, so the UI and the evals read only its fields.

Besides the result, every answer lists its assumptions: choices the system made for the
user that change what the numbers mean. Today those are:
    - the data is a random sample, from a given CFPB snapshot, covering given dates;
    - no date filter means every year in the data;
    - product and issue names are CFPB's current ones, with older names mapped to them;
    - a long result was cut off for display.
The text and assumptions never change the SQL or the rows, so they can't change a score.
"""

import re
from dataclasses import dataclass, field

from query import executor


@dataclass
class Answer:
    text: str                                              # the answer in words
    sql: str = ""                                          # the SQL that produced it
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)  # choices made for the user
    error: str | None = None                               # why the SQL was unusable
    route: str = "sql"                                     # which router path produced it


def compose(question: str, sql: str, columns: list[str], rows: list[tuple], max_rows: int | None = None) -> Answer:
    """Builds the Answer for a query result.

    A single cell is the answer itself; anything else is summarized by its size. If the
    executor was given `max_rows` and returned more (it fetches one extra), the rows are
    trimmed to `max_rows` and the cut is listed as an assumption.
    """
    truncated = max_rows is not None and len(rows) > max_rows
    rows = rows[:max_rows] if truncated else rows
    if len(columns) == 1 and len(rows) == 1:
        text = _format_value(rows[0][0])
    elif truncated:
        text = f"Returned more than {max_rows:,} rows; showing the first {max_rows:,}."
    else:
        text = f"Returned {len(rows):,} row(s)."
    assumptions = _assumptions(sql)
    if truncated:
        assumptions.append(f"Only the first {max_rows:,} rows were fetched; add a filter or LIMIT to see specific rows.")
    return Answer(text=text, sql=sql, columns=columns, rows=rows, assumptions=assumptions)


def out_of_scope(reply: str) -> Answer:
    """The Answer for a message the router sent down the out-of-scope path."""
    return Answer(
        text=reply,
        assumptions=["Not a question about the CFPB complaint data, so no SQL was run."],
        route="out_of_scope",
    )


def _assumptions(sql: str) -> list[str]:
    """The data-coverage and naming assumptions behind `sql` (see the module docstring)."""
    assumptions = []
    info = _load_info()
    if info:
        snapshot = f" of the CFPB export from {info['snapshot_date']}" if info.get("snapshot_date") else ""
        assumptions.append(
            f"Data is a random sample of {info['rows_loaded']:,} of {info['csv_rows']:,} complaints{snapshot}; "
            "counts are for the sample, not all complaints."
            if info["rows_loaded"] < info["csv_rows"]
            else f"Data is all {info['rows_loaded']:,} complaints{snapshot}."
        )
    lowered = sql.lower()
    if not re.search(r"date_received|date received|date_sent|date sent", lowered) and info:
        assumptions.append(
            f"No date filter: covers every complaint received from {info['first_date_received']} "
            f"to {info['last_date_received']}."
        )
    if re.search(r"\bdim_product\b|\bdim_issue\b", lowered):
        assumptions.append(
            "Product and issue names are CFPB's current categories; names used before the 2017 "
            "and 2023 renames were mapped to them, so all years are included."
        )
    return assumptions


def _load_info() -> dict | None:
    """The one row of raw_load_info (written by pipeline/load.py), or None if it's missing."""
    try:
        columns, rows = executor.run("SELECT * FROM raw_load_info")
    except Exception:  # an older database without the table: just skip these assumptions
        return None
    return dict(zip(columns, rows[0])) if rows else None


def _format_value(value) -> str:
    """A single result value for reading: thousands separators, at most 4 decimals."""
    if isinstance(value, bool) or value is None:
        return str(value)
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:,.4f}".rstrip("0").rstrip(".")
    return str(value)

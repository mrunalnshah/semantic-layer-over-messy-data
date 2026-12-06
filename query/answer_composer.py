"""Answer composer: turns a query result into the answer the user sees.

`Answer` is also what ask() returns, so the UI and the evals read only its fields.

Besides the result, every answer lists its assumptions: choices the system made for the
user that change what the numbers mean. Today those are:
    - which data it is (all complaints, or a sample), from which snapshot, covering which dates;
    - no date filter means every year in the data;
    - whatever the architecture adds (e.g. renamed categories were mapped to current names);
    - a long result was cut off for display.
The text and assumptions never change the SQL or the rows, so they can't change a score.
"""

import re
from dataclasses import dataclass, field

from query.executor import Database


@dataclass
class Trace:
    """How an answer was produced, for the benchmark's records (never shown in the chat).

    With the repair step on, `reply` is the last reply (the one whose SQL the answer
    used), `attempts` holds every earlier try that failed, and the token and time totals
    cover all of them.
    """
    model: str = ""
    prompt: str = ""          # the exact first prompt sent to the LLM
    reply: str = ""           # the LLM's raw reply (the last one, after any repairs)
    prompt_tokens: int = 0    # the whole prompt, as counted by Ollama (summed over calls)
    reply_tokens: int = 0
    llm_seconds: float = 0.0
    sql_seconds: float = 0.0  # checking plus running the SQL (summed over tries)
    attempts: list[dict] = field(default_factory=list)  # failed tries before the last: reply, sql, error_type, error
    plan: dict | None = None  # with the plan step: the plan the model wrote, as code read it
    parts: list[dict] = field(default_factory=list)  # with the plan step: how each part was answered


@dataclass
class Answer:
    text: str                                              # the answer in words
    sql: str = ""                                          # the SQL that produced it
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)  # choices made for the user
    error: str | None = None                               # why the SQL was unusable
    error_type: str | None = None                          # its label: no_sql, parse_error, ..., timeout
    route: str = "sql"                                     # which router path produced it
    architecture: str = ""                                 # which architecture answered
    truncated: bool = False                                # more rows than max_rows came back
    trace: Trace | None = None
    parts: list["Answer"] = field(default_factory=list)    # with the plan step: one answer per part, in order


def compose(question: str, sql: str, columns: list[str], rows: list[tuple], db: Database,
            extra_assumptions: list[str] = (), max_rows: int | None = None) -> Answer:
    """Builds the Answer for a query result run against `db`.

    A single cell is the answer itself; anything else is summarized by its size.
    `extra_assumptions` come from the architecture. If the executor was given `max_rows`
    and returned more (it fetches one extra), the rows are trimmed to `max_rows`,
    `truncated` is set, and the cut is listed as an assumption.
    """
    truncated = max_rows is not None and len(rows) > max_rows
    rows = rows[:max_rows] if truncated else rows
    if len(columns) == 1 and len(rows) == 1:
        text = _format_value(rows[0][0])
    elif truncated:
        text = f"Returned more than {max_rows:,} rows; showing the first {max_rows:,}."
    else:
        text = f"Returned {len(rows):,} row(s)."
    assumptions = _assumptions(sql, db) + list(extra_assumptions)
    if truncated:
        assumptions.append(f"Only the first {max_rows:,} rows were fetched; add a filter or LIMIT to see specific rows.")
    return Answer(text=text, sql=sql, columns=columns, rows=rows, assumptions=assumptions, truncated=truncated)


def out_of_scope(reply: str) -> Answer:
    """The Answer for a message the router sent down the out-of-scope path."""
    return Answer(
        text=reply,
        assumptions=["Not a question about the CFPB complaint data, so no SQL was run."],
        route="out_of_scope",
    )


def _assumptions(sql: str, db: Database) -> list[str]:
    """The data-coverage assumptions behind `sql` (see the module docstring)."""
    assumptions = []
    info = _load_info(db)
    if info:
        snapshot = f" of the CFPB export from {info['snapshot_date']}" if info.get("snapshot_date") else ""
        assumptions.append(
            f"Data is a random sample of {info['rows_loaded']:,} of {info['csv_rows']:,} complaints{snapshot}; "
            "counts are for the sample, not all complaints."
            if info["rows_loaded"] < info["csv_rows"]
            else f"Data is all {info['rows_loaded']:,} complaints{snapshot}."
        )
    windows = list(dict.fromkeys(re.findall(r"time_window\s*=\s*'([^']+)'", sql, re.I)))
    if windows:  # a ready table (s5) keeps one row per time window: the SQL picks one
        assumptions.append(f"Time window: {', '.join(windows)}.")
    elif info and not re.search(DATE_FILTER, sql.lower()):
        assumptions.append(
            f"No date filter: covers every complaint received from {info['first_date_received']} "
            f"to {info['last_date_received']}."
        )
    return assumptions


# SQL that limits the dates: the date columns, or s1's yes/no columns for the time words
# (in_last_month, in_this_year, ...).
DATE_FILTER = r"date_received|date received|date_sent|date sent|\bin_(?:last|this|same_period)_\w+"


def _load_info(db: Database) -> dict | None:
    """The one row of main.raw_load_info (written by pipeline/load.py), or None if it's missing."""
    try:
        columns, rows = db.run("SELECT * FROM main.raw_load_info")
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

"""Answer composer: turns a query result into the answer the user sees.

`Answer` is also what ask() returns, so the UI and the evals read only its fields.
"""

from dataclasses import dataclass, field


@dataclass
class Answer:
    text: str                                              # the answer in words
    sql: str = ""                                          # the SQL that produced it
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)  # choices made for the user
    error: str | None = None                               # why the SQL was unusable


def compose(question: str, sql: str, columns: list[str], rows: list[tuple]) -> Answer:
    """Builds the Answer for a query result.

    Placeholder: ignores `question`. A single cell is the answer; anything else is
    summarized by its row count.
    """
    if len(columns) == 1 and len(rows) == 1:
        text = str(rows[0][0])
    else:
        text = f"Returned {len(rows):,} row(s)."
    return Answer(text=text, sql=sql, columns=columns, rows=rows)
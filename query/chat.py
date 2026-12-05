"""Chat UI (Chainlit): shows each answer with its SQL, result table and assumptions.

Run from the project root, then open http://localhost:8000:
    uv run chainlit run query/chat.py

Pick the architecture and dataset with environment variables (defaults: s2_semantic_layer, full):
    ARCHITECTURE=s0_raw_schema CFPB_DATASET=sample uv run chainlit run query/chat.py
"""

import chainlit as cl

from query.answer_composer import Answer
from query.ask import ask

MAX_ROWS_SHOWN = 20  # display limit only; the Answer keeps every row
MAX_CELL_CHARS = 80  # complaint narratives can run to pages


@cl.on_message
async def on_message(message: cl.Message) -> None:
    answer = await cl.make_async(ask)(message.content)  # ask() blocks; keep it off the event loop
    await cl.Message(content=to_markdown(answer)).send()


def to_markdown(answer: Answer) -> str:
    """Renders an Answer as one Markdown message."""
    if answer.route == "out_of_scope":  # a conversational reply: no SQL, table or bold headline
        return answer.text + "\n\n*" + " ".join(answer.assumptions) + "*"
    parts = [f"**{answer.text}**"]
    if answer.sql:
        parts.append(f"```sql\n{answer.sql}\n```")
    if answer.columns:
        parts.append(_table(answer.columns, answer.rows[:MAX_ROWS_SHOWN]))
        if len(answer.rows) > MAX_ROWS_SHOWN:
            parts.append(f"Showing {MAX_ROWS_SHOWN} of {len(answer.rows):,} rows.")
    if answer.assumptions:
        parts.append("**Assumptions**\n" + "\n".join(f"- {a}" for a in answer.assumptions))
    else:
        parts.append("Assumptions: none")
    return "\n\n".join(parts)


def _table(columns: list[str], rows: list[tuple]) -> str:
    """A Markdown table of `rows` under a header of `columns`."""
    lines = [_row(columns), "|" + " --- |" * len(columns)]
    lines += [_row(row) for row in rows]
    return "\n".join(lines)


def _row(values) -> str:
    """One Markdown table row. Pipes and newlines inside values would break the table."""
    cells = []
    for value in values:
        text = str(value).replace("|", "\\|").replace("\n", " ")
        cells.append(text if len(text) <= MAX_CELL_CHARS else text[: MAX_CELL_CHARS - 1] + "…")
    return "| " + " | ".join(cells) + " |"
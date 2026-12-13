"""Chat UI (Chainlit): shows each answer with its SQL, result table and assumptions.

Run from the project root, then open http://localhost:8000:
    uv run chainlit run query/chat.py

Pick the architecture and dataset with environment variables (defaults: s2_semantic_layer, full):
    ARCHITECTURE=s0_raw_schema CFPB_DATASET=sample uv run chainlit run query/chat.py
"""

import chainlit as cl
import ollama
from chainlit.input_widget import Select

from query import llm
from query.answer_composer import Answer
from query.ask import ask

MAX_ROWS_SHOWN = 20  # display limit only; the Answer keeps every row
MAX_CELL_CHARS = 80  # complaint narratives can run to pages


def installed_models() -> list[str]:
    """The models Ollama has pulled (embedding models excluded), default model first."""
    names = sorted(m.model for m in ollama.list().models if "embed" not in m.model)
    default = next((n for n in names if n.split(":")[0] == llm.MODEL.split(":")[0]), None)
    return ([default] if default else []) + [n for n in names if n != default]


@cl.on_chat_start
async def on_chat_start() -> None:
    """Shows a model picker in the chat settings (the gear next to the message box)."""
    models = installed_models()
    settings = await cl.ChatSettings([Select(id="model", label="Model (Ollama)", values=models, initial_index=0)]).send()
    cl.user_session.set("model", settings["model"])


@cl.on_settings_update
async def on_settings_update(settings: dict) -> None:
    cl.user_session.set("model", settings["model"])


@cl.on_message
async def on_message(message: cl.Message) -> None:
    model = cl.user_session.get("model")  # None until the picker has loaded: ask() then uses the default
    answer = await cl.make_async(lambda: ask(message.content, model=model))()  # ask() blocks; keep it off the event loop
    await cl.Message(content=f"*Model: {model or llm.MODEL}*\n\n" + to_markdown(answer)).send()


def to_markdown(answer: Answer) -> str:
    """Renders an Answer as one Markdown message: with the plan step and several parts,
    each part gets its own heading, SQL and table."""
    if answer.route == "out_of_scope":  # a conversational reply: no SQL, table or bold headline
        return answer.text + "\n\n*" + " ".join(answer.assumptions) + "*"
    if len(answer.parts) > 1:
        return _parts_markdown(answer)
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


def _parts_markdown(answer: Answer) -> str:
    """One section per part, in order, then the plan's notes and guesses, then every
    assumption once (parts often share them)."""
    asks = [entry.get("ask", "") for entry in answer.trace.parts] if answer.trace else []
    sections = []
    for n, part in enumerate(answer.parts, 1):
        ask = asks[n - 1] if len(asks) == len(answer.parts) else ""
        lines = [f"### Part {n}" + (f": {ask}" if ask else "")]
        if part.route == "out_of_scope":
            lines.append(f"*{part.text}*")
        elif part.error_type:
            lines.append(f"**Couldn't answer:** {part.error or part.error_type}")
        else:
            lines.append(f"**{part.text}**")
        if part.sql:
            lines.append(f"```sql\n{part.sql}\n```")
        if part.columns:
            lines.append(_table(part.columns, part.rows[:MAX_ROWS_SHOWN]))
            if len(part.rows) > MAX_ROWS_SHOWN:
                lines.append(f"Showing {MAX_ROWS_SHOWN} of {len(part.rows):,} rows.")
        sections.append("\n\n".join(lines))
    # The combined text starts with one line per part (shown above); the rest are the
    # plan's notes (matched names) and guesses.
    notes = answer.text.split("\n")[len(answer.parts):]
    if notes:
        sections.append("\n".join(f"- {line}" for line in notes))
    assumptions = list(dict.fromkeys(answer.assumptions))
    sections.append("**Assumptions**\n" + "\n".join(f"- {a}" for a in assumptions) if assumptions
                    else "Assumptions: none")
    return "\n\n---\n\n".join(sections)


def _table(columns: list[str], rows: list[tuple]) -> str:
    """A Markdown table of `rows` under a header of `columns`."""
    lines = [_row(columns), "|" + " --- |" * len(columns)]
    lines += [_row(row) for row in rows]
    return "\n".join(lines)


def _cell(value) -> str:
    """A value as shown: a decimal rounded for reading (2 places, or 4 below 1, so a share
    like 0.0412 keeps its digits); everything else as it is. The Answer keeps full values."""
    if isinstance(value, float):
        text = f"{value:,.2f}" if abs(value) >= 1 else f"{value:.4f}"
        return text.rstrip("0").rstrip(".") if "." in text else text
    return str(value)


def _row(values) -> str:
    """One Markdown table row. Pipes and newlines inside values would break the table."""
    cells = []
    for value in values:
        text = _cell(value).replace("|", "\\|").replace("\n", " ")
        cells.append(text if len(text) <= MAX_CELL_CHARS else text[: MAX_CELL_CHARS - 1] + "…")
    return "| " + " | ".join(cells) + " |"
"""SQL compiler: turns the LLM's reply into one SQL string.

The LLM writes plain SQL (team decision), so compiling means finding the SQL in the
reply. This module owns the reply format: REPLY_FORMAT is what the prompt asks for and
compile_sql parses exactly that, so the two change together, here.
"""

import re

REPLY_FORMAT = "Reply with one DuckDB SQL query in a ```sql code block, and nothing else."

_CODE_BLOCK = re.compile(r"```[\w-]*[ \t]*\r?\n(.*?)```", re.DOTALL)


def compile_sql(reply: str) -> str:
    """Returns the SQL in `reply`: the first code block, or the whole reply if it has none."""
    match = _CODE_BLOCK.search(reply)
    sql = match.group(1) if match else reply  # small models sometimes skip the code block
    return sql.strip().rstrip(";")
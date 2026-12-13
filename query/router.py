"""Router: decides which path a question takes through the system.

Two paths:
    "sql"           a question about the complaint data: context -> LLM -> SQL -> answer
    "out_of_scope"  anything else (greetings, small talk, general knowledge, requests to
                    change data): the LLM writes a short reply saying it's out of scope

The LLM makes the call (llm.classify), because "is this about the data?" is a judgment
about meaning, not keywords. Only an empty message is decided without it. The router is
the same for every architecture, and the benchmark skips it (every case is a data
question), so it can't bias the comparison between them.
"""

from query import llm

SQL = "sql"
OUT_OF_SCOPE = "out_of_scope"


def route(question: str, model: str | None = None) -> str:
    """Returns SQL or OUT_OF_SCOPE for `question`. Raises if Ollama isn't running."""
    if not question.strip():
        return OUT_OF_SCOPE
    return SQL if llm.classify(question, model) == "data" else OUT_OF_SCOPE

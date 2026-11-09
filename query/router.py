"""Router: decides which path a question takes through the system.

What it should decide is an open question (see context.md). Until then there is one
path, "sql", and every question takes it.
"""


def route(question: str) -> str:
    """Returns the name of the path `question` takes. Placeholder: always "sql"."""
    return "sql"
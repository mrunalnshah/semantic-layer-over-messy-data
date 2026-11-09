"""Context builder: picks what the LLM is told about the data for a given question.

This is the only module that differs between setups (raw schema, clean tables, clean
tables + semantic layer). Keeping everything else fixed is what makes the comparison fair.
"""

from query import executor


def build_context(question: str, route: str) -> str:
    """Returns the context for `question` as prompt text.

    Placeholder: ignores both arguments and describes the `complaints` table as a
    CREATE TABLE statement. Column names are quoted because the raw ones contain
    spaces and question marks.
    """
    _, rows = executor.run("DESCRIBE complaints")
    columns = ",\n".join(f'  "{name}" {column_type}' for name, column_type, *_ in rows)
    return f"CREATE TABLE complaints (\n{columns}\n);"
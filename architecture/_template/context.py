"""<sN_short_name> context: <one line on what the LLM is told>.

build_context() returns the text that goes into the prompt as {context}. It gets the
question (use it, or ignore it and send the same context every time) and `db`, the
dataset's database seen through this architecture's schema only:

    db.describe(table)  -> [(column, type), ...]
    db.tables()         -> {table: {column: type}}
    db.run(sql)         -> (columns, rows), read-only

Rules (architecture/README.md): never read anything under eval/, never tune to specific
benchmark questions, keep everything this architecture needs inside its folder.

Print the context from the project root:
    uv run python -m architecture.<sN_short_name>.context --dataset sample
"""


def build_context(question: str, db) -> str:
    """Required. Starts as the baseline: the raw table's CREATE TABLE. Make it yours.

    raw_complaints is visible only with `tables: raw`. With your own tables (`self`) or
    another architecture's, `db` sees those tables instead: describe them here.
    """
    columns = ",\n".join(f'  "{name}" {column_type}' for name, column_type in db.describe("raw_complaints"))
    return f"CREATE TABLE raw_complaints (\n{columns}\n);"


# Optional hooks: delete what you don't need.

def validate(db) -> list[str]:
    """Problems found after the tables are built (empty list = OK). The pipeline stops on any."""
    return []


def assumptions(sql: str) -> list[str]:
    """Notes shown to chat users about what an answer from `sql` means. Never scored."""
    return []


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    from architecture import load
    from pipeline import datasets

    parser = argparse.ArgumentParser(description="Print this architecture's context.")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    name = Path(__file__).resolve().parent.name
    print(build_context("", load(name).database(datasets.get(parser.parse_args().dataset))))

"""s0 context: the raw table's schema and nothing else.

The LLM sees one CREATE TABLE statement for raw_complaints, exactly as load.py stored it:
the CSV's own column names (quoted, since they contain spaces and question marks) and
their types, which are all VARCHAR. Every other architecture should beat this.

Print it from the project root:
    uv run python -m architecture.s0_raw_schema.context --dataset sample
"""


def build_context(question: str, db) -> str:
    """CREATE TABLE raw_complaints (...). `question` is not used."""
    columns = ",\n".join(f'  "{name}" {column_type}' for name, column_type in db.describe("raw_complaints"))
    return f"CREATE TABLE raw_complaints (\n{columns}\n);"


if __name__ == "__main__":
    import argparse

    from architecture import load
    from pipeline import datasets

    parser = argparse.ArgumentParser(description="Print the s0 context.")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    print(build_context("", load("s0_raw_schema").database(datasets.get(parser.parse_args().dataset))))

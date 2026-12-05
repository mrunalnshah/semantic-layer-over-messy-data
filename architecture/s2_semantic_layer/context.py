"""s2 context: s1's clean tables plus the whole semantic layer.

Same CREATE TABLE statements as s1, now with the meaning from s1's semantic_layer.yml:
an "about" paragraph, table and column descriptions as comments, allowed values or
examples for category columns, the 15 metrics as SQL expressions, and the glossary.
Rendering lives in s1's context.py, so s1 and s2 differ only in with_meaning.

Print it from the project root:
    uv run python -m architecture.s2_semantic_layer.context --dataset sample
"""

from architecture.s1_clean_tables.context import assumptions, render  # noqa: F401  (assumptions is a hook)


def build_context(question: str, db) -> str:
    """s1's tables with the semantic layer. `question` is not used."""
    return render(db, with_meaning=True)


if __name__ == "__main__":
    import argparse

    from architecture import load
    from pipeline import datasets

    parser = argparse.ArgumentParser(description="Print the s2 context.")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    print(build_context("", load("s2_semantic_layer").database(datasets.get(parser.parse_args().dataset))))

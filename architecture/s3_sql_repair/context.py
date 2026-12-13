"""s3 context: exactly s2's, s1's clean tables plus the whole semantic layer.

s3 changes only the pipeline (architecture.yaml switches on one repair try), so its
context must stay identical to s2's: it is rendered by the same s1 function, with the
same argument. s2's own context.py does the same; importing s1 rather than s2 keeps the
dependency where `tables:` declares it, so s3's fingerprint covers it.

Print it from the project root:
    uv run python -m architecture.s3_sql_repair.context --dataset sample
"""

from architecture.s1_clean_tables.context import assumptions, render  # noqa: F401  (assumptions is a hook)


def build_context(question: str, db) -> str:
    """s1's tables with the semantic layer, as in s2. `question` is not used."""
    return render(db, with_meaning=True)


if __name__ == "__main__":
    import argparse

    from architecture import load
    from pipeline import datasets

    parser = argparse.ArgumentParser(description="Print the s3 context.")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    print(build_context("", load("s3_sql_repair").database(datasets.get(parser.parse_args().dataset))))

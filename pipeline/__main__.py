"""Runs the whole data pipeline for one dataset with one command:

    download (full dataset, if missing) -> load raw_complaints -> load the definitions
    (definitions/*.csv, into schema `definitions`) -> build each architecture's tables
    (dbt build, into its own schema; with pipeline: rag, its complaint profiles embedded
    into Qdrant) -> run each architecture's checks

Run from the project root:
    uv run python -m pipeline                                   # dataset "full": all of data/complaints.csv
    uv run python -m pipeline --dataset sample                  # CI: the committed 500-row sample
    uv run python -m pipeline --architecture s1_clean_tables   # just one architecture
    uv run python -m pipeline --rebuild                         # rebuild even if nothing changed
    uv run python -m pipeline --refresh                         # download a new CFPB snapshot first

Loading and building are skipped when already current (same CSV; same dbt project on the
same data), so rerunning is cheap. Stops at the first failing step with exit code 1.
"""

import argparse
import sys

import architecture
from pipeline import build, datasets, definitions, download, load


def main() -> int:
    parser = argparse.ArgumentParser(description="Download, load, build and check the CFPB data.")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    parser.add_argument("--architecture", "-a", action="append", choices=architecture.names(),
                        help="build only this architecture (repeatable; default: all)")
    parser.add_argument("--refresh", action="store_true", help="download a new CFPB snapshot (full dataset only)")
    parser.add_argument("--reload", action="store_true", help="reload raw_complaints even if the CSV is unchanged")
    parser.add_argument("--rebuild", action="store_true", help="rebuild architectures even if they are current")
    args = parser.parse_args()
    dataset = datasets.get(args.dataset)
    archs = [architecture.load(name) for name in (args.architecture or architecture.names())]

    _step(f"1/5 Data for dataset '{dataset.name}'")
    if dataset.name == "full" and (args.refresh or not dataset.csv_path.exists()):
        download.download(refresh=args.refresh)
    else:
        print(f"Using {dataset.csv_path}")

    _step("2/5 Load raw_complaints (untouched, every column text)")
    print(f"{load.load(dataset, force=args.reload or args.refresh):,} rows in {dataset.db_path}")

    _step("3/5 Load the definitions (definitions/*.csv, schema definitions)")
    print(f"definitions {definitions.load(dataset)}: {', '.join(definitions.tables())}")

    _step("4/5 Build each architecture's tables")
    built = set()
    for arch in archs:
        owner = arch.table_owner
        if owner is None:
            print(f"{arch.name}: queries raw_complaints, nothing to build")
        elif owner.name in built:
            print(f"{arch.name}: uses {owner.name}'s tables (above)")
        else:
            try:
                did_build = build.ensure_built(arch, dataset, force=args.rebuild)
            except build.BuildError as error:
                print(error)
                return 1
            built.add(owner.name)
            print(f"{arch.name}: {'built' if did_build else 'up to date'} (schema {owner.name})")

    indexed = set()
    for arch in archs:
        if arch.pipeline.rag == "off":
            continue
        from query import rag
        name = rag.collection(arch, dataset.db_path)
        if name in indexed:
            continue
        did_index = rag.ensure_index(arch, dataset, force=args.rebuild)
        indexed.add(name)
        print(f"{arch.name}: RAG index {name} {'built' if did_index else 'up to date'}")

    _step("5/5 Check each architecture")
    failed = False
    for arch in archs:
        problems = arch.validate(arch.database(dataset))
        for problem in problems:
            print(f"  {arch.name} PROBLEM: {problem}")
        failed |= bool(problems)
        if not problems:
            print(f"{arch.name}: OK")
    if failed:
        return 1
    print(f"\nReady. Benchmark: uv run python eval/run.py --dataset {dataset.name}")
    return 0


def _step(title: str) -> None:
    print(f"\n=== {title}", flush=True)


if __name__ == "__main__":
    sys.exit(main())

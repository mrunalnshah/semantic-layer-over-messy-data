"""Runs the whole data pipeline with one command:

    download (if needed) -> load a random sample into DuckDB -> dbt build -> check the semantic layer

Run from the project root:
    uv run python -m pipeline                          # 1,000,000-row sample of data/complaints.csv
    uv run python -m pipeline --refresh                # download today's CFPB file first
    uv run python -m pipeline --rows 10000             # small, fast database
    uv run python -m pipeline --csv data/sample.csv    # use a given CSV, no download (CI does this)

Each step can still be run on its own: `python -m pipeline.download`, `python -m
pipeline.load`, `dbt build` in pipeline/dbt, `python -m pipeline.semantic_layer`.
Stops at the first failing step with a non-zero exit code.
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

from pipeline import download, load, semantic_layer

DBT_DIR = Path(__file__).resolve().parent / "dbt"


def main() -> int:
    parser = argparse.ArgumentParser(description="Download, load, model and check the CFPB data.")
    parser.add_argument("--csv", type=Path, help="use this CSV instead of downloading (default: data/complaints.csv)")
    parser.add_argument("--refresh", action="store_true", help="download a new CFPB snapshot even if one exists")
    parser.add_argument("--rows", type=int, default=load.DEFAULT_ROWS, help=f"rows to sample (default: {load.DEFAULT_ROWS:,})")
    parser.add_argument("--seed", type=int, default=load.DEFAULT_SEED, help=f"sample seed (default: {load.DEFAULT_SEED})")
    args = parser.parse_args()

    _step("1/4 Download")
    csv_path = args.csv or download.download(refresh=args.refresh)

    _step(f"2/4 Load a random sample of up to {args.rows:,} rows into DuckDB")
    print(f"Loaded {load.load(csv_path, args.rows, args.seed):,} rows into {load.DB_PATH}")

    _step("3/4 dbt build (seeds, models, tests)")
    # dbt runs as a child process from its own folder; CFPB_DB_PATH tells profiles.yml the
    # absolute database path, so it doesn't depend on where this command was started.
    env = {**os.environ, "CFPB_DB_PATH": str(load.DB_PATH)}
    dbt_build = [sys.executable, "-c", "from dbt.cli.main import cli; cli()", "build"]  # this venv's dbt, any OS
    if subprocess.call(dbt_build, cwd=DBT_DIR, env=env) != 0:
        print("dbt build failed: see the errors above (full log: pipeline/dbt/logs/dbt.log).")
        return 1

    _step("4/4 Check the semantic layer against the database")
    from query.executor import run  # the read-only executor the LLM's SQL uses, too

    layer = semantic_layer.load()
    problems = semantic_layer.validate(layer, run)
    for problem in problems:
        print("  PROBLEM:", problem)
    if problems:
        return 1
    print(f"OK: {len(layer.tables)} tables, {len(layer.metrics)} metrics. Start the chat with: "
          "uv run chainlit run query/chat.py")
    return 0


def _step(title: str) -> None:
    print(f"\n=== {title}", flush=True)


if __name__ == "__main__":
    sys.exit(main())

"""Stage 1: copies the raw CFPB CSV into DuckDB as the table `raw_complaints`.

The copy is faithful: every column stays text, and nothing is renamed or cleaned.
All cleaning lives in dbt, so this file doesn't change when the cleaning rules do.

Run from the project root:
    uv run python -m pipeline.load                    # data/complaints.csv, first 10,000 rows
    uv run python -m pipeline.load --limit 1000000    # experiment size
"""

import argparse
from pathlib import Path

import duckdb

# The one database file for every stage. Python modules import DB_PATH from here;
# pipeline/dbt/profiles.yml can't import Python, so it repeats the path.
DB_PATH = Path(__file__).resolve().parents[1] / "data" / "cfpb.duckdb"


def load(csv_path: Path, limit: int) -> int:
    """Replaces `raw_complaints` with the first `limit` rows of the CSV. Returns the row count."""
    DB_PATH.parent.mkdir(exist_ok=True)
    with duckdb.connect(str(DB_PATH)) as con:
        con.execute("DROP TABLE IF EXISTS raw_complaints")
        con.read_csv(str(csv_path), all_varchar=True).limit(limit).create("raw_complaints")
        return con.execute("SELECT count(*) FROM raw_complaints").fetchone()[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Copy the CFPB CSV into DuckDB.")
    parser.add_argument("csv", nargs="?", type=Path, default=DB_PATH.parent / "complaints.csv")
    parser.add_argument("--limit", type=int, default=10_000, help="rows to copy (default: 10,000)")
    args = parser.parse_args()
    print(f"Loaded {load(args.csv, args.limit):,} rows into {DB_PATH}")
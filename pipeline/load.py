"""Stage 1, step 1: copies the raw CFPB CSV into DuckDB as the table `raw_complaints`.

The copy is faithful: every column stays text, and nothing is renamed or cleaned.
All cleaning lives in dbt, so this file doesn't change when the cleaning rules do.

Which rows: a random sample, not the first N. The CSV is ordered newest-first, so its
first rows all come from the last two years and hide the 2017 and 2023 category renames
the cleaning has to handle. The sample is deterministic: a row is in it if its hashed
Complaint ID (plus a seed) is among the N smallest, so the same CSV, row count and seed
always give the same rows, on any machine and any number of threads.

Next to the data it writes `raw_load_info` (one row): where the rows came from, the CFPB
snapshot date, how many rows the CSV had and how many were loaded. The answer composer
reads it to tell users what the numbers cover.

Run from the project root:
    uv run python -m pipeline.load                        # data/complaints.csv, 1,000,000 random rows
    uv run python -m pipeline.load --rows 10000           # a quick, small database
    uv run python -m pipeline.load data/sample.csv        # CI: the committed 500-row sample
"""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import duckdb

# The one database file for every stage. Python modules import DB_PATH from here;
# pipeline/dbt/profiles.yml can't import Python, so it repeats the path.
DB_PATH = Path(__file__).resolve().parents[1] / "data" / "cfpb.duckdb"

DEFAULT_ROWS = 1_000_000  # the experiment size from the proposal
DEFAULT_SEED = 42


def load(csv_path: Path, rows: int = DEFAULT_ROWS, seed: int = DEFAULT_SEED) -> int:
    """Replaces `raw_complaints` with a `rows`-row random sample of the CSV. Returns the row count.

    A CSV with `rows` rows or fewer is loaded whole. Raises FileNotFoundError if the CSV
    is missing (run `python -m pipeline.download` first).
    """
    if not csv_path.exists():
        raise FileNotFoundError(f"{csv_path} not found. Download it with: uv run python -m pipeline.download")
    DB_PATH.parent.mkdir(exist_ok=True)
    with duckdb.connect(str(DB_PATH)) as con:
        con.execute("DROP TABLE IF EXISTS raw_complaints")
        # all_varchar: raw stays raw. ORDER BY hash(...) LIMIT n is an exact, repeatable sample;
        # the Complaint ID tie-break keeps it stable even if two hashes collide.
        con.execute(
            """
            CREATE TABLE raw_complaints AS
            SELECT * FROM read_csv(?, all_varchar = true)
            ORDER BY hash("Complaint ID", ?::INTEGER), "Complaint ID"
            LIMIT ?
            """,
            [str(csv_path), seed, rows],
        )
        loaded = con.execute("SELECT count(*) FROM raw_complaints").fetchall()[0][0]  # read fully: DuckDB 2 rejects new work while a result is half-read
        csv_rows = con.execute("SELECT count(*) FROM read_csv(?, all_varchar = true)", [str(csv_path)]).fetchall()[0][0]  # read fully: DuckDB 2 rejects new work while a result is half-read
        _write_load_info(con, csv_path, csv_rows, loaded, seed)
        return loaded


def _write_load_info(con: duckdb.DuckDBPyConnection, csv_path: Path, csv_rows: int, loaded: int, seed: int) -> None:
    """Replaces `raw_load_info` with one row describing this load (see the module docstring)."""
    snapshot_file = csv_path.parent / "snapshot.json"
    snapshot = json.loads(snapshot_file.read_text(encoding="utf-8")) if snapshot_file.exists() else {}
    con.execute("DROP TABLE IF EXISTS raw_load_info")
    con.execute(
        """
        CREATE TABLE raw_load_info AS
        SELECT ?::VARCHAR AS source_file,
               ?::DATE AS snapshot_date,          -- the day CFPB published the export (NULL if unknown)
               ?::BIGINT AS csv_rows,
               ?::BIGINT AS rows_loaded,
               ?::INTEGER AS sample_seed,
               (SELECT min(try_cast("Date received" AS DATE)) FROM raw_complaints) AS first_date_received,
               (SELECT max(try_cast("Date received" AS DATE)) FROM raw_complaints) AS last_date_received,
               ?::TIMESTAMP AS loaded_at
        """,
        [
            csv_path.name,
            snapshot.get("snapshot_date"),
            csv_rows,
            loaded,
            seed,
            datetime.now(timezone.utc).replace(tzinfo=None),
        ],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Copy a random sample of the CFPB CSV into DuckDB.")
    parser.add_argument("csv", nargs="?", type=Path, default=DB_PATH.parent / "complaints.csv")
    parser.add_argument("--rows", type=int, default=DEFAULT_ROWS, help=f"rows to sample (default: {DEFAULT_ROWS:,})")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help=f"sample seed (default: {DEFAULT_SEED})")
    args = parser.parse_args()
    print(f"Loaded {load(args.csv, args.rows, args.seed):,} rows into {DB_PATH}")

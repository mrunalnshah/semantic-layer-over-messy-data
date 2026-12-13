"""Stage 1, step 1: copies a dataset's raw CSV into its DuckDB file as `raw_complaints`.

The copy is faithful: every column stays text, and nothing is renamed or cleaned.
Cleaning belongs to the architectures (architecture/*/dbt), so this file doesn't change
when cleaning rules do, and the raw-schema baseline sees the data exactly as CFPB ships it.

Which rows: the whole CSV, unless the dataset asks for a sample (see pipeline/datasets.py).
A sample is deterministic: a row is in it if its hashed Complaint ID (plus a seed) is among
the N smallest, so the same CSV, row count and seed give the same rows on any machine.

Next to the data it writes `raw_load_info` (one row): the source file, its SHA-256, the
CFPB snapshot date, row counts and the dataset fingerprint. The fingerprint is what the
benchmark checks before scoring: frozen answers only count for the data they came from.

Run from the project root:
    uv run python -m pipeline.load                     # dataset "full": every row of data/complaints.csv
    uv run python -m pipeline.load --dataset sample    # CI: the committed 500-row sample
    uv run python -m pipeline.load --force             # reload even if the CSV hasn't changed
"""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from pipeline import datasets
from pipeline.datasets import Dataset


def load(dataset: Dataset, force: bool = False) -> int:
    """Replaces `raw_complaints` in the dataset's database with its CSV rows. Returns the row count.

    Skips the load (and says so) when the database already holds this exact CSV file
    (same size and modification time) with the same row count and seed, unless `force`.
    Raises FileNotFoundError if the CSV is missing (run `python -m pipeline.download`).
    """
    csv_path = dataset.csv_path
    if not csv_path.exists():
        raise FileNotFoundError(f"{csv_path} not found. Download it with: uv run python -m pipeline.download")
    stat = csv_path.stat()
    dataset.db_path.parent.mkdir(exist_ok=True)
    with duckdb.connect(str(dataset.db_path)) as con:
        if not force and _already_loaded(con, dataset, stat.st_size, stat.st_mtime):
            loaded = con.execute("SELECT rows_loaded FROM raw_load_info").fetchall()[0][0]
            print(f"{csv_path.name} is already loaded ({loaded:,} rows); skipping the load.")
            return loaded
        print(f"Hashing {csv_path.name} ({stat.st_size / 1e9:.2f} GB) ...", flush=True)
        csv_sha256 = _sha256(csv_path)
        print("Loading rows into DuckDB ...", flush=True)
        con.execute("DROP TABLE IF EXISTS raw_complaints")
        if dataset.rows is None:
            con.execute("CREATE TABLE raw_complaints AS SELECT * FROM read_csv(?, all_varchar = true)", [str(csv_path)])
        else:
            # ORDER BY hash(...) LIMIT n is an exact, repeatable sample; the Complaint ID
            # tie-break keeps it stable even if two hashes collide.
            con.execute(
                """
                CREATE TABLE raw_complaints AS
                SELECT * FROM read_csv(?, all_varchar = true)
                ORDER BY hash("Complaint ID", ?::INTEGER), "Complaint ID"
                LIMIT ?
                """,
                [str(csv_path), dataset.seed, dataset.rows],
            )
        # fetchall: DuckDB 2 rejects new work while a result is half-read
        loaded = con.execute("SELECT count(*) FROM raw_complaints").fetchall()[0][0]
        csv_rows = (
            loaded if dataset.rows is None
            else con.execute("SELECT count(*) FROM read_csv(?, all_varchar = true)", [str(csv_path)]).fetchall()[0][0]
        )
        _write_load_info(con, dataset, csv_sha256, stat.st_size, stat.st_mtime, csv_rows, loaded)
        return loaded


def fingerprint(csv_sha256: str, rows: int | None, seed: int) -> str:
    """Identifies the loaded data: the CSV's bytes plus which of its rows were taken."""
    which = "all" if rows is None else f"sample:{rows}:seed:{seed}"
    return f"{csv_sha256[:16]}-{which}"


def _already_loaded(con: duckdb.DuckDBPyConnection, dataset: Dataset, size: int, mtime: float) -> bool:
    """True if raw_load_info says this exact file was loaded with the same row selection."""
    try:
        rows = con.execute(
            "SELECT csv_bytes, csv_mtime, dataset_fingerprint FROM raw_load_info"
        ).fetchall()
    except duckdb.Error:  # no raw_load_info yet, or one from before fingerprints
        return False
    if not rows:
        return False
    csv_bytes, csv_mtime, loaded_fingerprint = rows[0]
    which = loaded_fingerprint.split("-", 1)[1] if loaded_fingerprint else ""
    expected_which = fingerprint("", dataset.rows, dataset.seed).split("-", 1)[1]
    return csv_bytes == size and abs(csv_mtime - mtime) < 1 and which == expected_which


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(8 * 1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _write_load_info(con, dataset: Dataset, csv_sha256: str, size: int, mtime: float, csv_rows: int, loaded: int) -> None:
    """Replaces `raw_load_info` with one row describing this load (see the module docstring)."""
    snapshot_file = dataset.csv_path.parent / "snapshot.json"
    snapshot = json.loads(snapshot_file.read_text(encoding="utf-8")) if snapshot_file.exists() else {}
    con.execute("DROP TABLE IF EXISTS raw_load_info")
    con.execute(
        """
        CREATE TABLE raw_load_info AS
        SELECT ?::VARCHAR AS dataset,
               ?::VARCHAR AS dataset_fingerprint,  -- what benchmark answers are frozen against
               ?::VARCHAR AS source_file,
               ?::VARCHAR AS csv_sha256,
               ?::BIGINT AS csv_bytes,
               ?::DOUBLE AS csv_mtime,
               ?::DATE AS snapshot_date,           -- the day CFPB published the export (NULL if unknown)
               ?::BIGINT AS csv_rows,
               ?::BIGINT AS rows_loaded,
               ?::INTEGER AS sample_seed,          -- NULL when every row was loaded
               (SELECT min(try_cast("Date received" AS DATE)) FROM raw_complaints) AS first_date_received,
               (SELECT max(try_cast("Date received" AS DATE)) FROM raw_complaints) AS last_date_received,
               ?::TIMESTAMP AS loaded_at
        """,
        [
            dataset.name,
            fingerprint(csv_sha256, dataset.rows, dataset.seed),
            dataset.csv_path.name,
            csv_sha256,
            size,
            mtime,
            snapshot.get("snapshot_date"),
            csv_rows,
            loaded,
            None if dataset.rows is None else dataset.seed,
            datetime.now(timezone.utc).replace(tzinfo=None),
        ],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Copy a dataset's CSV into its DuckDB file.")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    parser.add_argument("--force", action="store_true", help="reload even if this CSV is already loaded")
    args = parser.parse_args()
    chosen = datasets.get(args.dataset)
    print(f"Loaded {load(chosen, args.force):,} rows into {chosen.db_path}")

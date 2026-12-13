"""Stage 1, step 2: copies the business definitions in definitions/*.csv into the dataset's
DuckDB file, one table per file in schema `definitions` (definitions/issue_severity.csv
becomes definitions.issue_severity).

The definitions are data that people approve, not code: which complaints are "serious",
for example. The benchmark's gold SQL reads them, so a question about serious complaints
has one approved answer. No architecture sees them unless it reads the schema on purpose:
the raw-schema baseline's search path is `main` only.

Every column is text and an empty field is NULL, as in raw_complaints. Next to the tables,
definitions._load_info records the files' fingerprint. Frozen answers are checked against
it, so editing a definition means refreezing the answers, never silently changing the
truth that earlier runs were scored against.

Run from the project root (python -m pipeline runs it for you):
    uv run python -m pipeline.definitions                    # dataset "full"
    uv run python -m pipeline.definitions --dataset sample
"""

import argparse
import hashlib
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from pipeline import datasets
from pipeline.datasets import Dataset

DEFINITIONS_DIR = Path(__file__).resolve().parents[1] / "definitions"
SCHEMA = "definitions"
LOAD_INFO = "_load_info"


def files() -> list[Path]:
    """The definition tables: every CSV in definitions/, in name order."""
    return sorted(DEFINITIONS_DIR.glob("*.csv"))


def tables() -> list[str]:
    """The table names the CSVs load as, without the schema (e.g. issue_severity)."""
    return [path.stem for path in files()]


def fingerprint() -> str:
    """Identifies the definitions on disk: each CSV's name and bytes. Line endings are
    ignored, so a Windows checkout and a Linux one agree."""
    digest = hashlib.sha256()
    for path in files():
        digest.update(path.name.encode() + b"\0" + path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()[:16]


def load(dataset: Dataset, force: bool = False) -> str:
    """Replaces schema `definitions` in the dataset's database with the CSVs on disk and
    returns their fingerprint. Skips the load when the database already holds exactly
    these files, unless `force`. Raises FileNotFoundError if the database doesn't exist yet
    (load the data first)."""
    if not dataset.db_path.exists():
        raise FileNotFoundError(f"{dataset.db_path} not found. Load the data first: uv run python -m pipeline.load")
    current = fingerprint()
    if not force and loaded_fingerprint(dataset) == current:
        print(f"Definitions {current} are already loaded; skipping.")
        return current
    with duckdb.connect(str(dataset.db_path)) as con:
        con.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        con.execute(f"CREATE SCHEMA {SCHEMA}")
        for path in files():
            con.execute(f'CREATE TABLE {SCHEMA}."{path.stem}" AS '
                        "SELECT * FROM read_csv(?, all_varchar = true, header = true)", [str(path)])
        con.execute(
            f"CREATE TABLE {SCHEMA}.{LOAD_INFO} AS SELECT ?::VARCHAR AS definitions_fingerprint, "
            "?::VARCHAR AS files, ?::TIMESTAMP AS loaded_at",
            [current, ", ".join(path.name for path in files()), datetime.now(timezone.utc).replace(tzinfo=None)],
        )
    return current


def loaded_fingerprint(dataset: Dataset) -> str | None:
    """The fingerprint of the definitions loaded into this dataset's database (None if none are)."""
    if not dataset.db_path.exists():
        return None
    try:
        with duckdb.connect(str(dataset.db_path), read_only=True) as con:
            rows = con.execute(f"SELECT definitions_fingerprint FROM {SCHEMA}.{LOAD_INFO}").fetchall()
    except duckdb.Error:  # no definitions schema yet
        return None
    return rows[0][0] if rows else None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Copy definitions/*.csv into a dataset's DuckDB file.")
    parser.add_argument("--dataset", choices=list(datasets.DATASETS), help="default: $CFPB_DATASET or full")
    parser.add_argument("--force", action="store_true", help="reload even if these definitions are already loaded")
    args = parser.parse_args()
    chosen = datasets.get(args.dataset)
    print(f"Loaded definitions {load(chosen, args.force)} ({', '.join(tables())}) into {chosen.db_path}")

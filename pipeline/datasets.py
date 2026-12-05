"""The datasets every stage runs against: which CSV, which DuckDB file, how many rows.

A dataset is frozen data. Benchmark answers are computed once per dataset and only ever
compared with runs on the same data, so each loaded database records a fingerprint of
exactly what it holds (see load.py), and the benchmark refuses to score a mismatch.

    full    all rows of data/complaints.csv, the CFPB snapshot on your machine (research runs)
    sample  data/sample.csv, 500 rows committed to git (CI and quick checks)

The current dataset comes from the CFPB_DATASET environment variable (default "full");
every command that takes --dataset passes it explicitly instead.

To add one (say, a 100k-row development sample), add a line to DATASETS. Its database
file is separate, so it can never be confused with another dataset's answers.
"""

import os
from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


@dataclass(frozen=True)
class Dataset:
    name: str
    csv_path: Path
    rows: int | None = None    # None: every row of the CSV; else a repeatable random sample
    seed: int = 42             # sample seed; ignored when rows is None

    @property
    def db_path(self) -> Path:
        """The DuckDB file holding this dataset's raw table and every architecture's tables."""
        return DATA_DIR / f"cfpb_{self.name}.duckdb"


DATASETS = {
    "full": Dataset("full", DATA_DIR / "complaints.csv"),
    "sample": Dataset("sample", DATA_DIR / "sample.csv"),
}
DEFAULT = "full"


def get(name: str | None = None) -> Dataset:
    """The dataset called `name`, or the current one ($CFPB_DATASET, default "full")."""
    name = (name or os.environ.get("CFPB_DATASET") or DEFAULT).strip().lower()
    if name not in DATASETS:
        raise ValueError(f"unknown dataset {name!r}; choose one of: {', '.join(DATASETS)}")
    return DATASETS[name]

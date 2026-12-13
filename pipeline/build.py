"""Stage 1, step 2: builds an architecture's own tables into a dataset's database.

An architecture with `tables: self` has a dbt project; building it means `dbt build`
(seeds, models, tests) into a DuckDB schema named after the architecture, next to the
untouched main.raw_complaints. Each architecture gets its own schema, so one's models can
never overwrite another's, and the raw table stays exactly as loaded.

A build is recorded in main._architecture_builds with the dbt project's fingerprint and
the dataset's. While both are unchanged the build is current and is skipped; edit a
model or reload the data and the next `ensure_built` rebuilds it from scratch.

One dbt project may read another's schema: s5's sources.yml reads s1_clean_tables.
`build_order` finds these from the `schema:` of each dbt source, so building s5 (or s9,
which uses s5's tables) builds s1 first, even on a machine where nothing is built yet.
"""

import os
import subprocess
import sys
from datetime import datetime, timezone

import duckdb
import yaml

import architecture
from architecture import ROOT as ARCHITECTURE_ROOT
from architecture import Architecture
from pipeline.datasets import Dataset


class BuildError(Exception):
    """dbt build failed (dbt's own output above says why), or the projects read each other in a loop."""


def reads_from(owner: Architecture) -> list[Architecture]:
    """The architectures whose schemas `owner`'s dbt project reads as sources, in name order.

    Read from the `schema:` of every source in the project's model YAML files. A schema
    that isn't an architecture (main, definitions) is loaded by the pipeline, not built.
    """
    project = yaml.safe_load((owner.dbt_dir / "dbt_project.yml").read_text(encoding="utf-8")) or {}
    names = set(architecture.names())
    found = set()
    for model_path in project.get("model-paths", ["models"]):
        for path in sorted((owner.dbt_dir / model_path).rglob("*.yml")):
            for source in (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("sources") or []:
                schema = source.get("schema")
                if schema in names and schema != owner.name:
                    found.add(schema)
    return [architecture.load(name).table_owner for name in sorted(found)]


def build_order(archs: list[Architecture]) -> list[Architecture]:
    """The dbt projects to build for `archs`: each one's table owner and every project it
    reads from, each after the ones it reads. Raises BuildError if two read each other."""
    order: list[Architecture] = []
    done, visiting = set(), []

    def visit(owner: Architecture) -> None:
        if owner.name in done:
            return
        if owner.name in visiting:
            loop = " -> ".join([*visiting[visiting.index(owner.name):], owner.name])
            raise BuildError(f"dbt projects read each other's schemas in a loop: {loop}")
        visiting.append(owner.name)
        for upstream in reads_from(owner):
            visit(upstream)
        visiting.pop()
        done.add(owner.name)
        order.append(owner)

    for arch in archs:
        if arch.table_owner is not None:
            visit(arch.table_owner)
    return order


def ensure_built(arch: Architecture, dataset: Dataset, force: bool = False) -> bool:
    """Makes sure the tables `arch` queries exist and are current. Returns True if it built.

    Raw-schema architectures need nothing. Raises BuildError if dbt fails.
    """
    owner = arch.table_owner
    if owner is None:
        return False
    if not force and is_current(owner, dataset):
        return False
    build(owner, dataset)
    return True


def is_current(owner: Architecture, dataset: Dataset) -> bool:
    """True if `owner`'s schema was built from its current dbt project on the current data."""
    record = _build_record(owner, dataset)
    return record is not None and record == (owner.dbt_fingerprint(), dataset_fingerprint(dataset))


def build(owner: Architecture, dataset: Dataset) -> None:
    """Drops `owner`'s schema and rebuilds it with dbt build. Raises BuildError if dbt fails."""
    print(f"Building {owner.name} into schema {owner.name} of {dataset.db_path.name} ...", flush=True)
    with duckdb.connect(str(dataset.db_path)) as con:
        con.execute(f'DROP SCHEMA IF EXISTS "{owner.name}" CASCADE')  # no leftovers from removed models
        con.execute("DELETE FROM main._architecture_builds WHERE schema_name = ?", [owner.name]) if _has_builds_table(con) else None
    env = {**os.environ, "CFPB_DB_PATH": str(dataset.db_path), "CFPB_SCHEMA": owner.name}
    command = [
        sys.executable, "-c", "from dbt.cli.main import cli; cli()",  # this venv's dbt, on any OS
        "build", "--project-dir", str(owner.dbt_dir), "--profiles-dir", str(ARCHITECTURE_ROOT),
    ]
    if subprocess.call(command, cwd=owner.dbt_dir, env=env) != 0:
        raise BuildError(f"dbt build failed for {owner.name} (full log: {owner.dbt_dir / 'logs' / 'dbt.log'})")
    data_fingerprint = dataset_fingerprint(dataset)  # read before opening for writing: DuckDB allows one mode per file
    with duckdb.connect(str(dataset.db_path)) as con:
        con.execute(
            "CREATE TABLE IF NOT EXISTS main._architecture_builds ("
            "schema_name VARCHAR PRIMARY KEY, dbt_fingerprint VARCHAR, dataset_fingerprint VARCHAR, built_at TIMESTAMP)"
        )
        con.execute(
            "INSERT OR REPLACE INTO main._architecture_builds VALUES (?, ?, ?, ?)",
            [owner.name, owner.dbt_fingerprint(), data_fingerprint,
             datetime.now(timezone.utc).replace(tzinfo=None)],
        )


def dataset_fingerprint(dataset: Dataset) -> str | None:
    """The fingerprint load.py recorded for the data in this dataset's database (None if not loaded)."""
    if not dataset.db_path.exists():
        return None
    with duckdb.connect(str(dataset.db_path), read_only=True) as con:
        try:
            return con.execute("SELECT dataset_fingerprint FROM main.raw_load_info").fetchall()[0][0]
        except (duckdb.Error, IndexError):
            return None


def _build_record(owner: Architecture, dataset: Dataset) -> tuple[str, str] | None:
    if not dataset.db_path.exists():
        return None
    with duckdb.connect(str(dataset.db_path), read_only=True) as con:
        if not _has_builds_table(con):
            return None
        rows = con.execute(
            "SELECT dbt_fingerprint, dataset_fingerprint FROM main._architecture_builds WHERE schema_name = ?",
            [owner.name],
        ).fetchall()
        return tuple(rows[0]) if rows else None


def _has_builds_table(con: duckdb.DuckDBPyConnection) -> bool:
    return bool(con.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_schema = 'main' AND table_name = '_architecture_builds'"
    ).fetchall())

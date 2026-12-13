"""Architectures: the competing ways of answering questions about the messy CFPB data.

Each folder here (except those starting with "_") is one architecture. It may change
four things, and nothing else, so a difference in benchmark accuracy can be traced to it:

    data      its own dbt models, built into its own DuckDB schema   (dbt/, tables: self),
              and whether its SQL may read the decided definitions   (definitions: true)
    context   what the LLM is told about the data                    (context.py)
    prompt    the instructions around that context                   (prompt.txt, optional)
    pipeline  which shared query-time steps it switches on           (architecture.yaml, optional)

Everything else is shared and fixed: the dataset, the LLM and its settings, pulling SQL
out of the reply, checking it, running it, scoring it, and the code of every pipeline
step. A step is written once, in query/, and every architecture may switch it on, so two
architectures with the same switches run the same code. See architecture/README.md for
how to write one, and architecture/_template/ for a starting point.

    from architecture import load
    arch = load("s0_raw_schema")
    db = arch.database(datasets.get("full"))
    context = arch.build_context("How many complaints are there?", db)
"""

import dataclasses
import hashlib
import importlib
import os
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from types import ModuleType

import yaml

from pipeline.datasets import Dataset
from pipeline.definitions import SCHEMA as DEFINITIONS_SCHEMA
from query.executor import Database

ROOT = Path(__file__).resolve().parent
DEFAULT = "s2_semantic_layer"  # what the chat UI uses when $ARCHITECTURE is not set
RAW = "raw"    # tables: raw   -> the LLM sees only main.raw_complaints, exactly as loaded
SELF = "self"  # tables: self  -> this folder's dbt/ project builds the tables

# Not part of an architecture's identity: build output and editor clutter.
_IGNORED_PARTS = {"target", "logs", "dbt_packages", "__pycache__", ".ipynb_checkpoints"}
_IGNORED_FILES = {".user.yml", ".DS_Store"}


class ArchitectureError(Exception):
    """An architecture folder is incomplete or inconsistent; the message says how to fix it."""


RAG_MODES = ("off", "always", "routed")
MAX_REPAIRS = 3  # more retries than this only add minutes per question: the model repeats itself


@dataclass(frozen=True)
class Pipeline:
    """The shared query-time steps an architecture switches on, under `pipeline:` in its
    architecture.yaml. Every switch is off by default, so an architecture that doesn't
    mention `pipeline:` runs the plain path: one prompt, one reply, one SQL.
    """
    # After unusable SQL (no SQL, doesn't parse, unknown table or column, DuckDB error,
    # timeout), show the model the error and let it write the SQL again, up to this many
    # times. A result that runs but is wrong is never retried: only the gold answer could
    # tell, and the system doesn't have it.
    repair: int = 0
    # Plan the question first (query/plan.py): one LLM call splits it into standalone parts,
    # and the architecture's context.py writes each part's SQL in code where it can
    # (plan_parts and part_sql). A part code can't write goes the plain path, with repair.
    plan: bool = False
    # With the plan on: check each part's result (the architecture's check_part), such as
    # no rows or the wrong number of rows. A suspicious result is tried once more by the
    # model, with the warning; if that still looks wrong, the first result is kept with a
    # caveat. A tie at the cut-off only gets a caveat.
    checks: bool = False
    # With the plan on: after a part's result is final, ask the model once whether the SQL
    # and result answer the whole question. A "no" sends the part back to the model once,
    # with its reason; if the retry can't run or fails the checks, the first result stays,
    # with a caveat. One verification per part, never a loop.
    verify: bool = False
    # With the plan on: which parts are answered from the complaint profiles in the RAG
    # index (query/rag.py) instead of by SQL. "off": none. "always": every part (the RAG
    # path alone). "routed": the router (query/part_router.py) sends each part to SQL, to
    # RAG, or leaves it out of scope. The architecture's context.py writes the profiles
    # (documents(db)); the pipeline embeds them into Qdrant when it builds.
    rag: str = "off"

    def switched_on(self) -> dict[str, int | bool]:
        """The switches that differ from the plain path, e.g. {"repair": 1, "plan": True}."""
        return {f.name: getattr(self, f.name) for f in dataclasses.fields(self)
                if getattr(self, f.name) != f.default}


@dataclass(frozen=True)
class Architecture:
    name: str              # the folder name; also its DuckDB schema when it builds tables
    title: str
    author: str
    summary: str
    tables: str            # RAW, SELF, or the name of the architecture whose tables it reuses
    folder: Path
    prompt_template: str | None  # None: the shared prompt in query/llm.py
    module: ModuleType     # its context.py
    pipeline: Pipeline = Pipeline()  # the shared steps it switches on
    builds_on: str | None = None     # the architecture it adds one change to; the report shows the gain over it
    definitions: bool = False        # its SQL may also read the decided definitions (schema definitions)

    @property
    def schema(self) -> str:
        """The DuckDB schema its SQL runs against."""
        return "main" if self.tables == RAW else self.name if self.tables == SELF else self.tables

    @property
    def table_owner(self) -> "Architecture | None":
        """The architecture whose dbt project builds the tables this one queries (None for raw)."""
        if self.tables == RAW:
            return None
        return self if self.tables == SELF else load(self.tables)

    @property
    def dbt_dir(self) -> Path:
        return self.folder / "dbt"

    def database(self, dataset: Dataset) -> Database:
        """The dataset's database, seen through this architecture's schema only, plus the
        decided definitions (such as the severity table) when architecture.yaml says
        `definitions: true`."""
        return Database(dataset.db_path, (self.schema, DEFINITIONS_SCHEMA) if self.definitions else (self.schema,))

    def build_context(self, question: str, db: Database) -> str:
        """What the LLM is told about the data before `question` (context.py's build_context)."""
        return self.module.build_context(question, db)

    def validate(self, db: Database) -> list[str]:
        """Problems found by context.py's optional validate(db), run after each build."""
        hook = getattr(self.module, "validate", None)
        return list(hook(db)) if hook else []

    def assumptions(self, sql: str) -> list[str]:
        """Notes for the user about what `sql`'s answer means (context.py's optional assumptions)."""
        hook = getattr(self.module, "assumptions", None)
        return list(hook(sql)) if hook else []

    def fingerprint(self) -> str:
        """Identifies this exact version: every file in the folder, plus the architecture
        whose tables it reuses. Stored with each run, so results name what produced them."""
        digest = hashlib.sha256(_folder_digest(self.folder).encode())
        if self.tables not in (RAW, SELF):
            digest.update(load(self.tables).fingerprint().encode())
        return digest.hexdigest()[:16]

    def dbt_fingerprint(self) -> str:
        """Identifies the dbt project alone: a build is current while this is unchanged."""
        return hashlib.sha256(_folder_digest(self.dbt_dir).encode()).hexdigest()[:16]


def names() -> list[str]:
    """Every architecture, in folder order (s0_..., s1_..., ...)."""
    return sorted(
        p.name for p in ROOT.iterdir()
        if p.is_dir() and not p.name.startswith(("_", ".")) and (p / "architecture.yaml").exists()
    )


def current() -> Architecture:
    """The architecture named by $ARCHITECTURE, or DEFAULT."""
    return load(os.environ.get("ARCHITECTURE") or DEFAULT)


@cache
def load(name: str) -> Architecture:
    """Reads architecture/<name>/. Raises ArchitectureError if it is missing or incomplete."""
    folder = ROOT / name
    spec_file = folder / "architecture.yaml"
    if name.startswith(("_", ".")) or not spec_file.exists():
        raise ArchitectureError(f"no architecture {name!r}; choose one of: {', '.join(names())}")
    if not name.isidentifier():
        raise ArchitectureError(f"{name!r}: a folder name must be a Python identifier (letters, digits, _)")
    spec = yaml.safe_load(spec_file.read_text(encoding="utf-8")) or {}
    missing = [key for key in ("title", "author", "summary", "tables") if not spec.get(key)]
    if missing:
        raise ArchitectureError(f"{spec_file}: missing {', '.join(missing)}")
    tables = str(spec["tables"]).strip()
    if tables == SELF and not (folder / "dbt" / "dbt_project.yml").exists():
        raise ArchitectureError(f"{name}: tables: self needs a dbt project at {folder / 'dbt'}")
    if tables not in (RAW, SELF):
        owner = load(tables)  # raises if it doesn't exist
        if owner.tables != SELF:
            raise ArchitectureError(f"{name}: tables: {tables} must name an architecture with tables: self")
    prompt_file = folder / "prompt.txt"
    prompt_template = prompt_file.read_text(encoding="utf-8") if prompt_file.exists() else None
    if prompt_template is not None:
        for field in ("{context}", "{question}", "{reply_format}"):
            if field not in prompt_template:
                raise ArchitectureError(f"{prompt_file}: must contain {field}")
    builds_on = str(spec["builds_on"]).strip() if spec.get("builds_on") else None
    if builds_on is not None and (builds_on == name or builds_on not in names()):
        raise ArchitectureError(f"{spec_file}: builds_on: {builds_on} must name another architecture "
                                f"({', '.join(n for n in names() if n != name)})")
    definitions = spec.get("definitions", False)
    if not isinstance(definitions, bool):
        raise ArchitectureError(f"{spec_file}: definitions: must be true or false, not {definitions!r}")
    try:
        module = importlib.import_module(f"architecture.{name}.context")
    except ModuleNotFoundError as error:
        raise ArchitectureError(f"{name}: needs a context.py with build_context(question, db)") from error
    if not callable(getattr(module, "build_context", None)):
        raise ArchitectureError(f"{name}/context.py: must define build_context(question, db)")
    return Architecture(
        name=name,
        title=" ".join(str(spec["title"]).split()),
        author=" ".join(str(spec["author"]).split()),
        summary=" ".join(str(spec["summary"]).split()),
        tables=tables,
        folder=folder,
        prompt_template=prompt_template,
        module=module,
        pipeline=parse_pipeline(spec.get("pipeline"), spec_file),
        builds_on=builds_on,
        definitions=definitions,
    )


def parse_pipeline(value, source: Path | str = "architecture.yaml") -> Pipeline:
    """The `pipeline:` section of an architecture.yaml as a Pipeline.

    Missing or empty means every switch off. Raises ArchitectureError for an unknown
    switch or a value out of range, naming `source`, so a typo can't silently run the
    plain path.
    """
    if value is None:
        return Pipeline()
    if not isinstance(value, dict):
        raise ArchitectureError(f"{source}: pipeline: must be a mapping of switches, e.g. pipeline: {{repair: 1}}")
    known = {f.name for f in dataclasses.fields(Pipeline)}
    unknown = sorted(set(value) - known)
    if unknown:
        raise ArchitectureError(f"{source}: unknown pipeline switch {', '.join(unknown)}; known: {', '.join(sorted(known))}")
    repair = value.get("repair", 0)
    if isinstance(repair, bool) or not isinstance(repair, int) or not 0 <= repair <= MAX_REPAIRS:
        raise ArchitectureError(f"{source}: pipeline repair must be a whole number from 0 to {MAX_REPAIRS}, not {repair!r}")
    plan = value.get("plan", False)
    if not isinstance(plan, bool):
        raise ArchitectureError(f"{source}: pipeline plan must be true or false, not {plan!r}")
    checks = value.get("checks", False)
    if not isinstance(checks, bool):
        raise ArchitectureError(f"{source}: pipeline checks must be true or false, not {checks!r}")
    if checks and not plan:
        raise ArchitectureError(f"{source}: pipeline checks needs plan: true (it checks each part's result)")
    verify = value.get("verify", False)
    if not isinstance(verify, bool):
        raise ArchitectureError(f"{source}: pipeline verify must be true or false, not {verify!r}")
    if verify and not plan:
        raise ArchitectureError(f"{source}: pipeline verify needs plan: true (it verifies each part's result)")
    rag = value.get("rag", "off")
    if rag not in RAG_MODES:
        raise ArchitectureError(f"{source}: pipeline rag must be one of {', '.join(RAG_MODES)}, not {rag!r}")
    if rag != "off" and not plan:
        raise ArchitectureError(f"{source}: pipeline rag needs plan: true (it answers each part)")
    return Pipeline(repair=repair, plan=plan, checks=checks, verify=verify, rag=rag)


def _folder_digest(folder: Path) -> str:
    """A digest of every file's path and bytes under `folder`, ignoring build output."""
    digest = hashlib.sha256()
    if not folder.exists():
        return ""
    for path in sorted(folder.rglob("*")):
        relative = path.relative_to(folder)
        if not path.is_file() or path.name in _IGNORED_FILES or _IGNORED_PARTS & set(relative.parts):
            continue
        digest.update(relative.as_posix().encode() + b"\0")
        # Normalize line endings, so a Windows checkout fingerprints like a Mac one.
        digest.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()

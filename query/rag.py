"""The RAG step (pipeline: rag): answer a part from complaint profiles retrieved from Qdrant.

The data has no complaint text, only fields, so embedding 19 million rows one by one
would retrieve near-identical rows and could never count anything. Instead the
architecture's context.py writes **profiles**: one document per company and product, per
company, product, issue and state, and one for the whole data. Each one gives the counts,
years, top issues, responses and timeliness that SQL computed over every complaint in it.
Every number a RAG answer can use was computed by SQL; the model only picks and words them.

    build time:  context.documents(db) -> embed (Ollama) -> Qdrant collection
                 recorded in main._rag_indexes; rebuilt when the profiles' code, the data
                 or the embedding model change
    query time:  part -> exact profiles for the names the plan matched (payload lookup)
                      -> vector search for the rest, among the profiles about any name the
                         part gives (all profiles when it gives none)
                      -> one structured LLM call: answer, table, sources
                      -> code checks every number against the profiles it was shown;
                         a row with a number not in them is dropped, and the answer says so

Qdrant runs in local mode (data/qdrant/, no server) unless $QDRANT_URL names a server.
The embedding model is $RAG_EMBED_MODEL, default nomic-embed-text, through Ollama.

The architecture's context.py provides:
    documents(db) -> iterable of {"id": str, "text": str, "payload": {...}}
payload keys used by retrieval: kind (overview, company, company_product, product, issue,
state), company, product, issue, state.
"""

import atexit
import hashlib
import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from functools import cache
from pathlib import Path

import duckdb

from query import llm
from query.answer_composer import Answer, Trace

EMBED_MODEL = os.environ.get("RAG_EMBED_MODEL", "nomic-embed-text")
QDRANT_URL = os.environ.get("QDRANT_URL", "")
QDRANT_PATH = Path(__file__).resolve().parents[1] / "data" / "qdrant"
INDEX_VERSION = "1"  # bump when the way documents are embedded or stored changes
BATCH = 64
TOP_K = 6                 # profiles shown to the model
MAX_CONTEXT_CHARS = 12_000  # about 3,500 tokens of profiles, inside the 8k window with the rules
# nomic-embed-text was trained with these task prefixes; other models ignore them harmlessly.
DOC_PREFIX, QUERY_PREFIX = "search_document: ", "search_query: "


class RagError(Exception):
    """The index is missing or out of date; the message says how to build it."""


# ---------------------------------------------------------------- the index


def owner(arch) -> str:
    """The architecture whose context.py writes the profiles (s12 reuses s11's index)."""
    module = arch.module.documents.__module__  # architecture.<name>.context
    return module.split(".")[1]


def collection(arch, db_path) -> str:
    """The Qdrant collection for this architecture's profiles on one dataset's database."""
    return f"{Path(db_path).stem}__{owner(arch)}"


def fingerprint(arch, data_fingerprint: str | None) -> str:
    """What the profiles depend on: the code that writes them (the owner's context.py), the
    tables it reads (their dbt project), the data and the embedding model. A README edit
    doesn't re-embed the full data."""
    import architecture
    source = architecture.load(owner(arch))
    code = (source.folder / "context.py").read_bytes().replace(b"\r\n", b"\n")
    tables = source.table_owner.dbt_fingerprint() if source.table_owner else "raw"
    parts = [hashlib.sha256(code).hexdigest(), tables, str(data_fingerprint), EMBED_MODEL, INDEX_VERSION]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]


@cache
def client():
    from qdrant_client import QdrantClient
    if QDRANT_URL:
        store = QdrantClient(url=QDRANT_URL)
    else:
        QDRANT_PATH.mkdir(parents=True, exist_ok=True)
        store = QdrantClient(path=str(QDRANT_PATH))  # local mode: one process at a time holds the folder
    atexit.register(store.close)  # before interpreter shutdown, when qdrant's own cleanup fails noisily
    return store


def embed(texts: list[str]) -> list[list[float]]:
    import ollama
    return ollama.embed(model=EMBED_MODEL, input=texts).embeddings


def ensure_index(arch, dataset, force: bool = False) -> bool:
    """Builds the architecture's profile index for `dataset` unless it is current. True if it built."""
    from pipeline.build import dataset_fingerprint
    name = collection(arch, dataset.db_path)
    wanted = fingerprint(arch, dataset_fingerprint(dataset))
    if not force and _record(dataset.db_path, name) == wanted and client().collection_exists(name):
        return False
    build_index(arch, dataset, name, wanted)
    return True


def build_index(arch, dataset, name: str, wanted: str) -> int:
    from qdrant_client import models
    import architecture
    source = architecture.load(owner(arch))
    print(f"Writing {source.name}'s complaint profiles from {dataset.db_path.name} ...", flush=True)
    started = time.perf_counter()
    docs = list(source.module.documents(source.database(dataset)))
    print(f"  {len(docs):,} profiles in {time.perf_counter() - started:.0f}s; embedding with {EMBED_MODEL} "
          f"into Qdrant collection {name} ({QDRANT_URL or QDRANT_PATH}) ...", flush=True)
    store = client()
    if store.collection_exists(name):
        store.delete_collection(name)
    size = len(embed([DOC_PREFIX + "size"])[0])
    store.create_collection(name, vectors_config=models.VectorParams(size=size, distance=models.Distance.COSINE))
    for key in ("kind", "company", "product", "issue", "state"):
        try:
            store.create_payload_index(name, key, models.PayloadSchemaType.KEYWORD)
        except Exception:  # local mode keeps no payload indexes; filtering still works
            pass
    for start in range(0, len(docs), BATCH):
        batch = docs[start:start + BATCH]
        vectors = embed([DOC_PREFIX + d["text"] for d in batch])
        store.upsert(name, points=[
            models.PointStruct(id=str(uuid.uuid5(uuid.NAMESPACE_URL, d["id"])), vector=v,
                               payload={**d["payload"], "doc_id": d["id"], "text": d["text"]})
            for d, v in zip(batch, vectors)])
        done = start + len(batch)
        if done % (BATCH * 50) == 0 or done == len(docs):
            print(f"  {done:,}/{len(docs):,} embedded ({time.perf_counter() - started:.0f}s)", flush=True)
    with duckdb.connect(str(dataset.db_path)) as con:
        con.execute("CREATE TABLE IF NOT EXISTS main._rag_indexes (collection VARCHAR PRIMARY KEY, "
                    "fingerprint VARCHAR, documents INTEGER, embed_model VARCHAR, built_at TIMESTAMP)")
        con.execute("DELETE FROM main._rag_indexes WHERE collection = ?", [name])
        con.execute("INSERT INTO main._rag_indexes VALUES (?, ?, ?, ?, ?)",
                    [name, wanted, len(docs), EMBED_MODEL, datetime.now(timezone.utc).replace(tzinfo=None)])
    return len(docs)


def index_info(arch, db_path) -> dict:
    """What a run file records about the index it used."""
    name = collection(arch, db_path)
    return {"collection": name, "fingerprint": _record(db_path, name), "embed_model": EMBED_MODEL,
            "store": "server" if QDRANT_URL else "local"}


def _record(db_path, name: str) -> str | None:
    try:
        with duckdb.connect(str(db_path), read_only=True) as con:
            rows = con.execute("SELECT fingerprint FROM main._rag_indexes WHERE collection = ?", [name]).fetchall()
    except duckdb.Error:
        return None
    return rows[0][0] if rows else None


# ---------------------------------------------------------------- retrieval


def retrieve(ask: str, spec: dict, name: str, k: int = TOP_K) -> list[dict]:
    """The profiles for one part: exact ones first, for each name the plan matched, then the
    nearest by meaning (within the named company, if there is one). Each: {id, text, kind, score}."""
    from qdrant_client import models
    store = client()
    if not store.collection_exists(name):
        raise RagError(f"no RAG index {name}; build it: uv run python -m pipeline --architecture <name>")
    named = {key: str(spec.get(key) or "").strip() for key in ("company", "product", "issue", "state")}
    named = {key: value for key, value in named.items() if value}

    def match(**fields):
        return models.Filter(must=[models.FieldCondition(key=k_, match=models.MatchValue(value=v))
                                   for k_, v in fields.items()])

    lookups = []  # the profile that is exactly about what the part names
    if "company" in named and "product" in named:
        lookups.append(match(kind="company_product", company=named["company"], product=named["product"]))
    if "company" in named:
        lookups.append(match(kind="company", company=named["company"]))
    if "product" in named and "company" not in named:
        lookups.append(match(kind="product", product=named["product"]))
    if "issue" in named:
        lookups.append(match(kind="issue", issue=named["issue"]))
    if "state" in named:
        lookups.append(match(kind="state", state=named["state"].upper()))
    if not named:
        lookups.append(match(kind="overview"))
    found: dict[str, dict] = {}
    for condition in lookups:
        points, _ = store.scroll(name, scroll_filter=condition, limit=1, with_payload=True)
        for p in points:
            found.setdefault(p.payload["doc_id"], {"id": p.payload["doc_id"], "text": p.payload["text"],
                                                   "kind": p.payload.get("kind"), "score": 1.0, "how": "exact"})
    # The rest by meaning: among the profiles about anything the part names (any of them),
    # or among all profiles when it names nothing. Profiles about other companies or states
    # would only crowd the prompt.
    vector = embed([QUERY_PREFIX + ask])[0]
    scope = None
    if named:
        scope = models.Filter(should=[models.FieldCondition(key=key, match=models.MatchValue(
            value=value.upper() if key == "state" else value)) for key, value in named.items()])
    if len(found) < k:
        hits = store.query_points(name, query=vector, query_filter=scope, limit=k + len(found), with_payload=True).points
        for p in hits:
            if len(found) >= k:
                break
            found.setdefault(p.payload["doc_id"], {"id": p.payload["doc_id"], "text": p.payload["text"],
                                                   "kind": p.payload.get("kind"), "score": round(p.score, 4),
                                                   "how": "vector"})
    kept, size = [], 0
    for doc in found.values():
        if kept and size + len(doc["text"]) > MAX_CONTEXT_CHARS:
            break
        kept.append(doc)
        size += len(doc["text"])
    return kept


# ---------------------------------------------------------------- the answer


PROMPT = """You answer questions about US consumer complaints to the CFPB, using ONLY the \
complaint profiles below. Each profile was computed from the complaint database by SQL, so \
its numbers are exact.

{profiles}

Question: {question}

Rules:
- Use only facts written in the profiles. Copy every number exactly as it is written; never \
add, subtract, average or estimate numbers yourself.
- If the profiles do not hold what the question asks, set "answerable" to false and say in \
"answer" what is missing.
- "answer": one to three plain sentences that answer the question, citing profiles like [2].
- "table": the facts that answer the question, one item per row, as a label and its number \
copied from a profile (for example: label "Incorrect information on your report", value \
"249"). "label_name" and "value_name" name the two columns (for example "issue" and \
"complaints"). Use [] if one sentence answers it.
- "sources": the numbers of the profiles you used.
Reply as JSON: {{"answerable": true or false, "answer": "...", "label_name": "...", \
"value_name": "...", "table": [{{"label": "...", "value": "..."}}, ...], "sources": [...]}}"""
FORMAT = {
    "type": "object", "additionalProperties": False,
    "required": ["answerable", "answer", "label_name", "value_name", "table", "sources"],
    "properties": {
        "answerable": {"type": "boolean"},
        "answer": {"type": "string"},
        "label_name": {"type": "string"},
        "value_name": {"type": "string"},
        "table": {"type": "array", "items": {
            "type": "object", "required": ["label", "value"], "additionalProperties": False,
            "properties": {"label": {"type": "string"}, "value": {"type": "string"}}}},
        "sources": {"type": "array", "items": {"type": "integer"}},
    },
}
NUMBER = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?")


def answer_part(ask: str, spec: dict, arch, db, model: str | None, trace: Trace) -> tuple[Answer, dict]:
    """Answers one part from retrieved profiles. Returns (Answer, the run file's entry)."""
    name = collection(arch, db.path)
    started = time.perf_counter()
    docs = retrieve(ask, spec, name)
    retrieve_s = time.perf_counter() - started
    profiles = "\n\n".join(f"[{n}] {d['text']}" for n, d in enumerate(docs, 1))
    reply = llm.structured(PROMPT.format(profiles=profiles, question=ask), FORMAT, model)
    trace.prompt_tokens += reply.prompt_tokens
    trace.reply_tokens += reply.reply_tokens
    trace.llm_seconds += reply.seconds
    entry = {"ask": ask, "source": "rag", "prompt": reply.prompt, "reply": reply.text,
             "retrieved": [{"id": d["id"], "how": d["how"], "score": d["score"]} for d in docs],
             "retrieve_seconds": round(retrieve_s, 3)}
    try:
        out = json.loads(reply.text)
        if not isinstance(out, dict):
            raise ValueError
    except ValueError:
        entry["error"] = "unreadable reply"
        return Answer(text="Couldn't answer from the complaint profiles: the reply was unreadable.",
                      error="RagError: unreadable reply", error_type="rag_no_answer", route="rag"), entry
    text = str(out.get("answer") or "").strip()
    if not out.get("answerable", True) or not text:
        entry["answerable"] = False
        return Answer(text=f"The complaint profiles don't answer this. {text}".strip(),
                      error=f"RagError: not answerable: {text}", error_type="rag_no_answer", route="rag"), entry
    known = _numbers(profiles) | _numbers(ask)
    columns = [str(out.get("label_name") or "item").strip() or "item", str(out.get("value_name") or "value").strip() or "value"]
    rows, dropped = [], []
    for item in out.get("table") or []:
        if not isinstance(item, dict) or not str(item.get("label") or "").strip():
            continue
        label, value = str(item["label"]).strip(), str(item.get("value") or "").strip()
        row = (_cell(label), _cell(value) if value else None)
        (dropped if (_numbers(label) | _numbers(value)) - known else rows).append(row)
    unsupported = sorted(_numbers(text) - known)
    sources = [s for s in out.get("sources") or [] if isinstance(s, int) and 1 <= s <= len(docs)]
    entry.update({"sources": [docs[s - 1]["id"] for s in sources], "dropped_rows": [list(map(str, r)) for r in dropped],
                  "unsupported_numbers": unsupported})
    caveats = []
    if dropped:
        caveats.append(f"Check: {len(dropped)} row(s) the model wrote had numbers that are not in the profiles, "
                       "so they were left out.")
    if unsupported:
        caveats.append(f"Check: these numbers in the answer are not in the profiles: {', '.join(unsupported)}.")
    used = ", ".join(docs[s - 1]["id"] for s in sources) or ", ".join(d["id"] for d in docs)
    assumptions = [f"Answered from complaint profiles retrieved from the RAG index ({used}); every number in "
                   "a profile was computed by SQL over all the complaints it describes.", *caveats]
    answer = Answer(text=" ".join([text, *caveats]), columns=columns if rows else [], rows=rows,
                    assumptions=assumptions, route="rag")
    return answer, entry


def _numbers(text: str) -> set[str]:
    return {_norm(m) for m in NUMBER.findall(text)}


def _norm(number: str) -> str:
    number = number.replace(",", "")
    if "." in number:
        number = number.rstrip("0").rstrip(".")
    return number


def _cell(value):
    """A table cell as a number when it is one ("1,234" -> 1234, "12.5%" -> 12.5), else text."""
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    plain = text.rstrip("%").replace(",", "").strip()
    if re.fullmatch(r"-?\d+", plain):
        return int(plain)
    if re.fullmatch(r"-?\d+\.\d+", plain):
        return float(plain)
    return text

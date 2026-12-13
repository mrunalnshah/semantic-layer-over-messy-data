"""Checks for s11 (RAG over complaint profiles) and s12 (the part router), with a faked
model and fake embeddings in an in-memory Qdrant (no Ollama):

    - s11 is s10 plus `rag: always`, s12 is s11 plus `rag: routed`, every earlier step has it off;
    - rag needs the plan step, and takes only off, always or routed;
    - s12 reads s11's profiles, so the two share one index;
    - retrieval puts the exact profile for a matched name first, and searches only among
      the profiles about the names a part gives;
    - a RAG answer keeps the rows whose numbers are in the profiles, drops the rest with a
      caveat, and an unanswerable reply is an error the plan can fall back from;
    - the router is held to the plan's scope, and an unreadable reply changes nothing.
"""

import hashlib
import json
import math

import pytest

import architecture
from query import llm, part_router, rag
from query.answer_composer import Trace
from query.plan import Part

DOCS = [
    {"id": "overview:all", "text": "All complaints in the database. Complaints: 500.", "payload": {"kind": "overview"}},
    {"id": "company:ACME BANK", "text": "Company: ACME BANK. Complaints: 120. Most common issues: Late fees (70, 58.3%); "
     "Closing an account (50, 41.7%).", "payload": {"kind": "company", "company": "ACME BANK"}},
    {"id": "company_product:ACME BANK|Credit card", "text": "Company: ACME BANK. Product: Credit card. Complaints: 90.",
     "payload": {"kind": "company_product", "company": "ACME BANK", "product": "Credit card"}},
    {"id": "company:BETA LENDING", "text": "Company: BETA LENDING. Complaints: 40. Most common issues: Late fees (40).",
     "payload": {"kind": "company", "company": "BETA LENDING"}},
    {"id": "state:TX", "text": "State: Texas (TX). Complaints: 74.", "payload": {"kind": "state", "state": "TX"}},
]


def fake_embed(texts):
    """A deterministic bag-of-words vector, so similar texts are near each other."""
    out = []
    for text in texts:
        v = [0.0] * 32
        for word in text.lower().replace(":", " ").replace(".", " ").split():
            v[int(hashlib.md5(word.encode()).hexdigest(), 16) % 32] += 1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        out.append([x / norm for x in v])
    return out


@pytest.fixture
def index(monkeypatch):
    from qdrant_client import QdrantClient, models
    store = QdrantClient(":memory:")
    monkeypatch.setattr(rag, "client", lambda: store)
    monkeypatch.setattr(rag, "embed", fake_embed)
    store.create_collection("test", vectors_config=models.VectorParams(size=32, distance=models.Distance.COSINE))
    store.upsert("test", points=[models.PointStruct(id=n, vector=v, payload={**d["payload"], "doc_id": d["id"],
                                                                             "text": d["text"]})
                                 for n, (d, v) in enumerate(zip(DOCS, fake_embed([d["text"] for d in DOCS])))])
    return "test"


def test_switches():
    s10, s11, s12 = (architecture.load(n) for n in ("s10_answer_check", "s11_complaint_rag", "s12_rag_router"))
    assert s11.builds_on == "s10_answer_check" and s12.builds_on == "s11_complaint_rag"
    assert s11.pipeline.switched_on() == {**s10.pipeline.switched_on(), "rag": "always"}
    assert s12.pipeline.switched_on() == {**s10.pipeline.switched_on(), "rag": "routed"}
    later = {"s11_complaint_rag", "s12_rag_router"}
    assert all(architecture.load(n).pipeline.rag == "off" for n in architecture.names() if n not in later)


@pytest.mark.parametrize("value", [{"rag": "always"}, {"plan": True, "rag": "sometimes"}, {"plan": True, "rag": True}])
def test_rag_switch_is_checked(value):
    with pytest.raises(architecture.ArchitectureError):
        architecture.parse_pipeline(value)


def test_s12_shares_s11s_index():
    s11, s12 = architecture.load("s11_complaint_rag"), architecture.load("s12_rag_router")
    assert s12.module.documents is s11.module.documents
    assert rag.collection(s11, "data/cfpb_full.duckdb") == rag.collection(s12, "data/cfpb_full.duckdb")


def test_exact_profile_first_and_search_stays_with_the_names(index):
    docs = rag.retrieve("What do people complain about with Acme?", {"company": "ACME BANK"}, index, k=4)
    assert docs[0]["id"] == "company:ACME BANK" and docs[0]["how"] == "exact"
    assert {d["id"] for d in docs} == {"company:ACME BANK", "company_product:ACME BANK|Credit card"}


def test_company_and_product_gets_their_profile(index):
    docs = rag.retrieve("Acme credit cards", {"company": "ACME BANK", "product": "Credit card"}, index, k=2)
    assert [d["id"] for d in docs[:2]] == ["company_product:ACME BANK|Credit card", "company:ACME BANK"]


def test_nothing_named_starts_with_the_overview(index):
    docs = rag.retrieve("How many complaints are there?", {}, index, k=3)
    assert docs[0]["id"] == "overview:all" and len(docs) == 3


def _reply(payload):
    return llm.Reply(text=payload if isinstance(payload, str) else json.dumps(payload), prompt="p", model="m",
                     prompt_tokens=1, reply_tokens=1, seconds=0.1, messages=())


class _Arch:
    class module:
        documents = staticmethod(architecture.load("s11_complaint_rag").module.documents)


class _Db:
    path = "data/test.duckdb"


def _answer(monkeypatch, index, reply):
    monkeypatch.setattr(rag, "collection", lambda arch, db_path: index)
    monkeypatch.setattr(llm, "structured", lambda *a, **k: _reply(reply))
    return rag.answer_part("What do people complain about with Acme?", {"company": "ACME BANK"}, _Arch, _Db, None,
                           Trace())


def test_answer_keeps_numbers_from_the_profiles(monkeypatch, index):
    answer, entry = _answer(monkeypatch, index, {
        "answerable": True, "answer": "Mostly late fees [1].", "label_name": "issue", "value_name": "complaints",
        "table": [{"label": "Late fees", "value": "70"}, {"label": "Closing an account", "value": "50"},
                  {"label": "Overdrafts", "value": "33"}], "sources": [1]})
    assert answer.route == "rag" and not answer.error_type
    assert answer.columns == ["issue", "complaints"]
    assert answer.rows == [("Late fees", 70), ("Closing an account", 50)]  # 33 is in no profile
    assert entry["dropped_rows"] == [["Overdrafts", "33"]] and "left out" in answer.text
    assert entry["sources"] == ["company:ACME BANK"]


def test_answer_flags_a_number_it_made_up(monkeypatch, index):
    answer, entry = _answer(monkeypatch, index, {"answerable": True, "answer": "Acme got 999 complaints.",
                                                 "label_name": "", "value_name": "", "table": [], "sources": []})
    assert entry["unsupported_numbers"] == ["999"] and "999" in answer.text


@pytest.mark.parametrize("reply", ["not json", {"answerable": False, "answer": "No data on fees.", "label_name": "",
                                                "value_name": "", "table": [], "sources": []}])
def test_unanswered_is_an_error(monkeypatch, index, reply):
    answer, _ = _answer(monkeypatch, index, reply)
    assert answer.error_type == "rag_no_answer"


def test_router_is_held_to_the_plan(monkeypatch):
    parts = [Part(ask="a"), Part(ask="b"), Part(ask="c", out_of_scope="a prediction"), Part(ask="d", out_of_scope="why")]
    monkeypatch.setattr(llm, "structured", lambda *a, **k: _reply({"routes": ["rag", "none", "sql", "rag"]}))
    routes, _ = part_router.route_parts("q", parts)
    assert routes == ["rag", "sql", "none", "rag"]


@pytest.mark.parametrize("text", ["not json", json.dumps({"routes": ["rag"]})])
def test_router_defaults_to_the_old_path(monkeypatch, text):
    parts = [Part(ask="a"), Part(ask="b"), Part(ask="c", out_of_scope="advice")]
    monkeypatch.setattr(llm, "structured", lambda *a, **k: _reply(text))
    routes, _ = part_router.route_parts("q", parts)
    assert routes[1:] == ["sql", "none"]


def test_numbers_and_cells():
    assert rag._numbers("1,234 complaints (12.50%) in 2024") == {"1234", "12.5", "2024"}
    assert [rag._cell(v) for v in ("1,234", "12.5%", "Late fees", "142 of 142")] == [1234, 12.5, "Late fees", "142 of 142"]


def test_plan_routes_parts(monkeypatch):
    """rag: routed. Part 1 is answered by RAG; the profiles can't answer part 2, so it falls
    back to code's SQL; part 3 is out of scope and the router leaves it there."""
    from query import plan
    from query.answer_composer import Answer
    arch = architecture.load("s12_rag_router")
    parts = [Part(ask="describe acme"), Part(ask="count acme"), Part(ask="predict", out_of_scope="a prediction")]
    monkeypatch.setattr(arch.module, "plan_parts", lambda q, db, m: (plan.Plan(parts), _reply("{}")))
    monkeypatch.setattr(part_router, "route_parts", lambda q, p, m: (["rag", "rag", "none"], _reply("{}")))

    def fake_rag(ask, spec, arch_, db, model, trace):
        if ask == "describe acme":
            return Answer(text="late fees", columns=["issue", "n"], rows=[("Late fees", 70)], route="rag"), {
                "ask": ask, "source": "rag", "prompt": "p"}
        return Answer(text="no", error="x", error_type="rag_no_answer", route="rag"), {"ask": ask, "source": "rag",
                                                                                         "prompt": "p"}
    monkeypatch.setattr(rag, "answer_part", fake_rag)
    monkeypatch.setattr(arch.module, "part_sql", lambda part, earlier: "SELECT 120 AS n")
    monkeypatch.setattr(plan, "_run_code_sql", lambda *a, **k: (Answer(text="120", sql="SELECT 120 AS n",
                                                                       columns=["n"], rows=[(120,)]), None))
    monkeypatch.setattr(plan, "_check", lambda part, first, *a, **k: first)
    monkeypatch.setattr(plan, "_verify", lambda part, current, *a, **k: current)
    out = plan.answer("q", arch, None, model=None, max_rows=None, timeout_s=None)
    assert [p.route for p in out.parts] == ["rag", "sql", "out_of_scope"]
    assert out.trace.plan["routes"] == ["rag", "rag", "none"]
    assert [e["source"] for e in out.trace.parts] == ["rag", "code", "out_of_scope"]
    assert out.trace.parts[1]["rag_tried"]["source"] == "rag"

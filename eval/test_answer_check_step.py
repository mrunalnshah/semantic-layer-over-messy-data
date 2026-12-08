"""Checks for s10, the answer check (architecture/s10_answer_check), with a faked model (no Ollama):

    - s10 is s9 plus `verify: true`, and every earlier step has it off;
    - verify needs the plan step;
    - a "matches" verdict, an unreadable one, and a "no" without a reason leave the answer alone;
    - a "no" with a reason sends the part back once; a good retry is kept, a failing one is not.
"""

import json

import pytest

import architecture
from query import llm, plan
from query.answer_composer import Answer, Trace
from query.plan import Part


def test_s10_switches():
    s10 = architecture.load("s10_answer_check")
    assert s10.builds_on == "s9_worked_examples" and s10.pipeline.verify
    assert s10.pipeline.switched_on() == {"repair": 1, "plan": True, "checks": True, "verify": True}
    later = {"s11_complaint_rag", "s12_rag_router"}  # they build on s10 and keep its switches
    assert not any(architecture.load(n).pipeline.verify for n in architecture.names()
                   if n != "s10_answer_check" and n not in later)


def test_verify_needs_plan():
    with pytest.raises(architecture.ArchitectureError):
        architecture.parse_pipeline({"verify": True})


def _reply(**verdict):
    return llm.Reply(text=json.dumps(verdict), prompt="", model="m", prompt_tokens=1, reply_tokens=1, seconds=0.1,
                     messages=())


def _answer(sql="SELECT 1"):
    return Answer(text="1", sql=sql, columns=["n"], rows=[(1,)], trace=Trace())


@pytest.fixture
def arch():
    return architecture.load("s10_answer_check")


def run(monkeypatch, arch, verdict, retry):
    monkeypatch.setattr(llm, "structured", lambda *a, **k: verdict)
    calls = []
    monkeypatch.setattr(plan, "_by_model", lambda *a, **k: calls.append(k.get("note")) or retry)
    monkeypatch.setattr(arch.module, "check_part", lambda *a, **k: [])
    entry = {}
    first = _answer()
    out = plan._verify(Part(ask="q"), first, entry, arch, None, None, None, None, Trace())
    return out, first, entry, calls


@pytest.mark.parametrize("verdict", [_reply(matches=True, problem=""), _reply(matches=False, problem=""),
                                     llm.Reply(text="not json", prompt="", model="m", prompt_tokens=0,
                                               reply_tokens=0, seconds=0, messages=())])
def test_leaves_answer_alone(monkeypatch, arch, verdict):
    out, first, entry, calls = run(monkeypatch, arch, verdict, _answer())
    assert out is first and not calls


def test_good_retry_is_kept(monkeypatch, arch):
    better = _answer("SELECT 2")
    better.trace = Trace(prompt="p", reply="r")
    out, first, entry, calls = run(monkeypatch, arch, _reply(matches=False, problem="no state filter"), better)
    assert out is better and len(calls) == 1 and "no state filter" in calls[0]
    assert entry["verify"]["kept"] == "retry"


def test_failed_retry_keeps_first_with_caveat(monkeypatch, arch):
    bad = Answer(text="x", error="boom", error_type="execution_error", trace=Trace(prompt="p", reply="r"))
    out, first, entry, calls = run(monkeypatch, arch, _reply(matches=False, problem="no state filter"), bad)
    assert out is first and entry["verify"]["kept"] == "first" and "no state filter" in out.text

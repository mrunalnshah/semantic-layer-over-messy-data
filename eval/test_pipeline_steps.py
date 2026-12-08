"""Checks for the shared pipeline steps an architecture switches on (architecture.yaml's
`pipeline:`). They need the loaded dataset, but not Ollama: the LLM is replaced by
canned replies, so what is tested is the step's logic, not the model.

    - a pipeline section is read strictly: unknown switches and bad values are refused;
    - every switch is off unless a step turns it on, and a step keeps its parent's switches;
    - repair off (the default): unusable SQL is the answer, and the LLM is called once;
    - repair on: the error goes back to the LLM, and every failed try is recorded;
    - repair stops after its last try, and the last error is the answer's;
    - the repair call continues the same chat, ending with the error;
    - s3 differs from s2 only in its pipeline: the same context, the same tables.
"""

import dataclasses

import pytest

import architecture
from architecture import ArchitectureError, Pipeline, parse_pipeline
from pipeline import datasets
from query import llm
from query.ask import ask

DATASET = datasets.get()
BASELINE = architecture.load("s0_raw_schema")
BAD_SQL = "```sql\nSELECT no_such_column FROM raw_complaints\n```"
GOOD_SQL = "```sql\nSELECT count(*) AS n FROM raw_complaints\n```"


def _reply(text: str, prompt: str = "the prompt", messages: tuple = ()) -> llm.Reply:
    return llm.Reply(text=text, prompt=prompt, model="fake", prompt_tokens=100, reply_tokens=10, seconds=0.5,
                     messages=messages or ({"role": "user", "content": prompt},))


@pytest.fixture
def fake_llm(monkeypatch):
    """Replaces the two SQL calls: generate() returns `first`, each repair() the next of `repairs`."""
    calls = {"generate": 0, "repair": []}

    def install(first: str, repairs: list[str]):
        def generate(question, context, template=None, model=None):
            calls["generate"] += 1
            return _reply(first)

        def repair(previous, error):
            calls["repair"].append(error)
            return _reply(repairs[len(calls["repair"]) - 1], prompt=f"fix: {error}")

        monkeypatch.setattr(llm, "generate", generate)
        monkeypatch.setattr(llm, "repair", repair)
        return calls

    return install


def _with_repair(tries: int):
    return dataclasses.replace(BASELINE, pipeline=Pipeline(repair=tries))


def test_pipeline_section_is_read_strictly():
    assert parse_pipeline(None) == Pipeline()
    assert parse_pipeline({}) == Pipeline()
    assert parse_pipeline({"repair": 2}) == Pipeline(repair=2)
    assert parse_pipeline({"repair": 1, "plan": True}) == Pipeline(repair=1, plan=True)
    for bad in ({"repair": architecture.MAX_REPAIRS + 1}, {"repair": -1}, {"repair": True}, {"repair": "1"},
                {"retry": 1}, "repair", [1], {"plan": 1}, {"plan": "yes"}):
        with pytest.raises(ArchitectureError):
            parse_pipeline(bad)


def test_each_step_keeps_the_switches_of_the_step_it_builds_on():
    """Every switch is off unless a step turns it on: s0 to s2 run the plain path, s3 turns
    repair on, and a later step keeps the switches of the step it builds on. It may change
    the value of one of them, as its one change (s12 turns s11's rag: always into routed)."""
    for name in ("s0_raw_schema", "s1_clean_tables", "s2_semantic_layer"):
        assert architecture.load(name).pipeline == Pipeline(), name
    assert architecture.load("s3_sql_repair").pipeline == Pipeline(repair=1)
    for name in architecture.names():
        arch = architecture.load(name)
        if arch.builds_on:
            kept = architecture.load(arch.builds_on).pipeline.switched_on()
            own = arch.pipeline.switched_on()
            assert kept.keys() <= own.keys(), name
            assert sum(own[k] != v for k, v in kept.items()) <= 1, name


def test_repair_off_returns_the_unusable_sql(fake_llm):
    calls = fake_llm(BAD_SQL, repairs=[])
    answer = ask("How many?", BASELINE, DATASET.name, use_router=False, max_rows=1)
    assert answer.error_type == "unknown_column"
    assert calls == {"generate": 1, "repair": []}
    assert answer.trace.attempts == []


def test_repair_sends_the_error_back_and_records_the_failed_try(fake_llm):
    calls = fake_llm(BAD_SQL, repairs=[GOOD_SQL])
    answer = ask("How many?", _with_repair(1), DATASET.name, use_router=False, max_rows=1)
    assert answer.error_type is None and answer.columns == ["n"] and answer.rows[0][0] > 0
    assert len(calls["repair"]) == 1 and "no_such_column" in calls["repair"][0]
    [attempt] = answer.trace.attempts
    assert attempt["error_type"] == "unknown_column" and "no_such_column" in attempt["sql"]
    assert answer.trace.reply == GOOD_SQL
    assert (answer.trace.prompt_tokens, answer.trace.reply_tokens, answer.trace.llm_seconds) == (200, 20, 1.0)
    assert answer.trace.prompt == "the prompt"  # the first prompt, from which the run file recovers the context


def test_repair_stops_after_its_last_try(fake_llm):
    calls = fake_llm(BAD_SQL, repairs=["", BAD_SQL])  # an empty reply has no SQL
    answer = ask("How many?", _with_repair(2), DATASET.name, use_router=False, max_rows=1)
    assert answer.error_type == "unknown_column"  # the last try's error is the answer's
    assert [a["error_type"] for a in answer.trace.attempts] == ["unknown_column", "no_sql"]
    assert len(calls["repair"]) == 2


def test_repair_continues_the_same_chat(monkeypatch):
    sent = {}

    def chat(model, messages, options):
        sent.update(model=model, messages=messages, options=options)
        return {"message": {"content": GOOD_SQL}, "prompt_eval_count": 7, "eval_count": 3}

    monkeypatch.setattr(llm.ollama, "chat", chat)
    first = _reply(BAD_SQL, prompt="Answer the question ...")
    fixed = llm.repair(first, "Binder Error:\n  column   x not found " + "y" * 2_000)
    roles = [m["role"] for m in sent["messages"]]
    assert roles == ["user", "assistant", "user"]
    assert sent["messages"][0]["content"] == "Answer the question ..." and sent["messages"][1]["content"] == BAD_SQL
    follow_up = sent["messages"][2]["content"]
    assert "Binder Error: column x not found" in follow_up  # whitespace collapsed
    assert len(follow_up) < 1_400 and llm.REPLY_FORMAT in follow_up  # long errors are cut
    assert sent["options"] == llm.OPTIONS and sent["model"] == "fake"
    assert fixed.text == GOOD_SQL and fixed.messages == tuple(sent["messages"])


def test_s3_is_s2_plus_repair_only():
    s2, s3 = architecture.load("s2_semantic_layer"), architecture.load("s3_sql_repair")
    assert (s3.tables, s3.prompt_template, s3.builds_on) == (s2.tables, s2.prompt_template, "s2_semantic_layer")
    assert s3.pipeline == Pipeline(repair=1) and s2.pipeline == Pipeline()
    question = "How many complaints are there?"
    assert s3.build_context(question, s3.database(DATASET)) == s2.build_context(question, s2.database(DATASET))

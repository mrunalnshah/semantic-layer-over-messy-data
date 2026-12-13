"""llm.fresh_start: the benchmark loads the model afresh before each architecture, so
Ollama's prompt cache can't carry one architecture's prompts into the next one's replies.
Also the cap on a reply's length, which stops a model stuck in a loop.

Runs without Ollama: a fake stands in for the three calls fresh_start makes.
"""

from types import SimpleNamespace

import pytest

from query import llm


class FakeOllama:
    """Lists the model as loaded until `polls_to_unload` ps() calls after an unload request."""

    def __init__(self, loaded: bool, polls_to_unload: int = 2):
        self.loaded, self.polls_to_unload, self.unloading = loaded, polls_to_unload, False
        self.calls: list[str] = []

    def ps(self):
        self.calls.append("ps")
        if self.unloading:
            self.polls_to_unload -= 1
            if self.polls_to_unload <= 0:
                self.loaded = self.unloading = False
        return SimpleNamespace(models=[SimpleNamespace(model="llama3.2:latest")] if self.loaded else [])

    def generate(self, model, keep_alive=None, **kwargs):
        self.calls.append(f"unload {model}" if keep_alive == 0 else f"generate {model}")
        self.unloading = keep_alive == 0

    def chat(self, model, messages, options=None, **kwargs):
        self.calls.append(f"load {model}")
        self.loaded = True
        return {"message": {"content": "OK"}}


@pytest.fixture
def fake(monkeypatch, request):
    fake = FakeOllama(**request.param)
    for name in ("ps", "generate", "chat"):
        monkeypatch.setattr(llm.ollama, name, getattr(fake, name))
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)
    return fake


@pytest.mark.parametrize("fake", [{"loaded": True, "polls_to_unload": 3}], indirect=True)
def test_a_loaded_model_is_unloaded_and_loaded_again(fake):
    llm.fresh_start("llama3.2")
    # Unloaded first, then polled until Ollama no longer lists it, and only then loaded.
    assert fake.calls == ["ps", "unload llama3.2", "ps", "ps", "ps", "load llama3.2"]


@pytest.mark.parametrize("fake", [{"loaded": False}], indirect=True)
def test_a_model_not_in_memory_is_just_loaded(fake):
    llm.fresh_start("llama3.2")
    assert fake.calls == ["ps", "load llama3.2"]


@pytest.mark.parametrize("fake", [{"loaded": True, "polls_to_unload": 10**9}], indirect=True)
def test_it_gives_up_when_ollama_keeps_the_model(fake):
    with pytest.raises(RuntimeError, match="didn't unload llama3.2"):
        llm.fresh_start("llama3.2", timeout_s=0)
    assert "load llama3.2" not in fake.calls  # never runs a question on the old cache


def test_a_reply_is_capped_well_inside_the_context_window():
    """Without a cap, a model that repeats itself writes past the context window and never
    stops. The cap sits above every finished reply so far (904 tokens at most) and leaves
    the prompt most of the window."""
    assert 1_000 < llm.OPTIONS["num_predict"] <= llm.OPTIONS["num_ctx"] // 4

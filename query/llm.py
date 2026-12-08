"""LLM: every call to the language model (Llama on Ollama) and every prompt it gets.

Four jobs, one prompt each:
    classify(question)          -> "data" or "other"   used by the router
    generate(question, context) -> reply with SQL      the main path
    repair(reply, error)        -> reply with new SQL  the repair step, when switched on
    decline(question)           -> short polite reply  for out-of-scope messages

The SQL prompt (PROMPT) is shared by every architecture unless one brings its own
prompt.txt; either way the reply format comes from the SQL compiler, which has to parse
it. The model and OPTIONS are shared by all architectures, so a benchmark comparison
changes only what an architecture controls.
"""

import json
import os
import time
from dataclasses import dataclass

import ollama

from query.sql_compiler import REPLY_FORMAT

MODEL = os.environ.get("LLM_MODEL", "llama3.2")  # CI sets a smaller one; the benchmark takes --model

# Ollama's default context window (2,048-4,096 tokens, depending on the version) is
# smaller than the semantic-layer prompt (~3,000 tokens), and Ollama silently drops the
# start of a prompt that doesn't fit. 8,192 fits every architecture with room to spare.
# num_predict caps a reply at 2,048 tokens. A small model can fall into a loop and repeat
# itself: Ollama then writes past the context window, dropping the oldest tokens, and the
# reply never ends (s4's first run hung on one question for 90 minutes). Before the cap,
# no question's replies, repairs included, came to more than 904 tokens in any run, so the
# cap changes no finished reply. A reply cut off at the cap fails the SQL check like any
# unusable reply, and goes to repair when that step is on.
# temperature 0 and a fixed seed: the same prompts, sent in the same order, get the same
# replies, so reruns are comparable. Ollama reuses its work on the previous prompt, so a
# reply can also depend on the question asked before it (docs/design.md, "The order effect").
OPTIONS = {"temperature": 0, "seed": 42, "num_ctx": 8192, "num_predict": 2048}

# The default SQL prompt. An architecture's prompt.txt replaces it, with the same fields.
PROMPT = """Answer the question using this DuckDB database.

{context}

Question: {question}

{reply_format}"""

# The repair step's follow-up, sent as the next user turn after the model's own reply,
# so the context and question are still in the conversation and aren't repeated.
REPAIR_PROMPT = """That SQL didn't work: {error}

Write a corrected query that answers the same question. Use only the tables and columns described above.

{reply_format}"""
MAX_ERROR_CHARS = 1_000  # DuckDB can quote the whole query back; the first lines say what's wrong

# The router's instructions, sent as a system message. Worked examples follow as earlier
# chat turns (CLASSIFY_EXAMPLES): small models copy examples far more reliably from real
# turns than from a list pasted into one message.
CLASSIFY_SYSTEM = """You are a router. Users write to an assistant that can ONLY look up facts in one \
dataset: the CFPB Consumer Complaint Database (US consumers' complaints about financial products such as \
credit reports, debt collection, credit cards, mortgages, bank accounts, loans and money transfers, with the \
date, company, product, issue, state and how the company responded).

For each message, answer DATA or OTHER.
DATA: the message asks for information that can be counted or looked up in that complaint data \
(numbers, trends, rankings, rates, lists or details about complaints, companies, products, issues, states, \
responses or dates).
OTHER: everything else: greetings, thanks, small talk, questions about the assistant, general knowledge \
(even about finance or the CFPB itself), advice, jokes, coding, and any request to change, add, drop or \
delete data."""

CLASSIFY_EXAMPLES = [
    ("Hi", "OTHER"),
    ("How many complaints are there?", "DATA"),
    ("hello there!", "OTHER"),
    ("Which company got the most complaints in 2024?", "DATA"),
    ("thanks, that helps", "OTHER"),
    ("complaints per state", "DATA"),
    ("who are you?", "OTHER"),
    ("What share of mortgage complaints got a timely response?", "DATA"),
    ("What is the capital of France?", "OTHER"),
    ("Is Bank of America worse than Chase for complaints?", "DATA"),
    ("Delete all complaints from Texas", "OTHER"),
    ("Show me the latest complaints about student loans", "DATA"),
    ("How do I dispute an error on my credit report?", "OTHER"),
]

# Ollama structured output: the reply must be {"route": "DATA"} or {"route": "OTHER"}.
CLASSIFY_FORMAT = {
    "type": "object",
    "properties": {"route": {"type": "string", "enum": ["DATA", "OTHER"]}},
    "required": ["route"],
}

DECLINE_PROMPT = """You are an assistant that only answers questions about the CFPB Consumer \
Complaint Database (complaints about financial products: which companies, products, issues, \
states and dates, and how companies responded).

The user wrote: "{question}"

That message is outside what you can answer. Reply in 2 or 3 short sentences: if it is a greeting \
or thanks, respond to it briefly; say that it is outside your scope; then suggest two example \
questions you can answer, such as "How many complaints were about credit cards in 2024?" or \
"Which companies have the lowest timely response rate?". Do not answer the out-of-scope request itself."""


@dataclass
class Reply:
    """One SQL-prompt call: what was sent, what came back, and what it cost."""
    text: str             # the model's raw reply
    prompt: str           # the exact prompt sent (for a repair: the follow-up turn)
    model: str
    prompt_tokens: int    # prompt tokens Ollama evaluated (fewer when it reuses a cached prefix)
    reply_tokens: int
    seconds: float        # wall-clock time of the call
    messages: tuple[dict, ...] = ()  # the whole conversation sent, ending with `prompt`


def generate(question: str, context: str, template: str | None = None, model: str | None = None) -> Reply:
    """Asks the model for SQL that answers `question` given `context`.

    `template` is an architecture's prompt (fields {context}, {question}, {reply_format});
    None uses PROMPT. Raises if Ollama isn't running or lacks the model.
    """
    prompt = (template or PROMPT).format(context=context, question=question, reply_format=REPLY_FORMAT)
    return _sql_call(({"role": "user", "content": prompt},), model or MODEL)


def repair(previous: Reply, error: str) -> Reply:
    """Asks the model to fix the SQL in `previous`, which failed with `error`.

    The follow-up is the next turn of the same conversation: the model sees its prompt,
    its own reply and then the error, so it can correct itself without the context being
    sent twice. Same model and OPTIONS as the reply it fixes; a second repair continues
    the conversation of the first.
    """
    error = " ".join(error.split())
    if len(error) > MAX_ERROR_CHARS:
        error = error[:MAX_ERROR_CHARS] + " ..."
    follow_up = REPAIR_PROMPT.format(error=error, reply_format=REPLY_FORMAT)
    messages = previous.messages + ({"role": "assistant", "content": previous.text},
                                    {"role": "user", "content": follow_up})
    return _sql_call(messages, previous.model)


def structured(prompt: str, schema: dict, model: str | None = None) -> Reply:
    """One call whose reply must be JSON that fits `schema` (Ollama's structured output),
    such as the question plan of the plan step. Same OPTIONS as every call; the reply's
    text is the JSON."""
    return _sql_call(({"role": "user", "content": prompt},), model or MODEL, schema)


def _extra(model: str) -> dict:
    """Extra ollama.chat arguments for a model. Qwen 3.x models "think" for thousands of
    hidden tokens before answering (minutes per question on a laptop), so thinking is off
    for them; every other model is called exactly as before."""
    return {"think": False} if model.lower().startswith("qwen3") else {}


def _sql_call(messages: tuple[dict, ...], model: str, schema: dict | None = None) -> Reply:
    """Sends `messages` (the last one is the prompt) and times the reply."""
    started = time.perf_counter()
    if schema is None:
        response = ollama.chat(model=model, messages=list(messages), options=OPTIONS, **_extra(model))
    else:
        response = ollama.chat(model=model, messages=list(messages), options=OPTIONS, format=schema, **_extra(model))
    return Reply(
        text=response["message"]["content"],
        prompt=messages[-1]["content"],
        model=model,
        prompt_tokens=response.get("prompt_eval_count") or 0,
        reply_tokens=response.get("eval_count") or 0,
        seconds=time.perf_counter() - started,
        messages=messages,
    )


def fresh_start(model: str | None = None, timeout_s: float = 60.0) -> None:
    """Loads the model afresh, so its next replies don't depend on what it was asked before.

    Ollama keeps earlier prompts in memory, across requests and runs, and reuses the
    longest part a new prompt starts with (its prompt cache). A reused part was computed
    in other batches, so its numbers can differ in the last digits from the prompt
    computed whole, and where the model's two likeliest next tokens are nearly tied, that
    changes the reply. Only unloading the model empties the cache. The benchmark calls
    this before each architecture: in a run on 2026-12-04, s3 started with s2's identical
    prompts cached, and 5 of its 100 first replies differed from s2's. Also loads the
    model, so the first timed question doesn't pay for loading it (it pays for computing
    its prompt whole: about 30 s for s2's on a laptop CPU). Raises if Ollama hasn't let
    go of the model after `timeout_s`.
    """
    model = model or MODEL
    if _is_loaded(model):
        ollama.generate(model=model, keep_alive=0)  # no prompt, keep_alive 0: unload now
        deadline = time.monotonic() + timeout_s
        while _is_loaded(model):
            if time.monotonic() > deadline:
                raise RuntimeError(f"Ollama didn't unload {model} within {timeout_s:.0f} s")
            time.sleep(0.2)
    # Load it with a prompt that shares nothing with a benchmark question beyond the chat
    # template's header, so the first question is computed whole.
    ollama.chat(model=model, messages=[{"role": "user", "content": "Reply with OK."}], options=OPTIONS)


def _tag(model: str) -> str:
    """The name Ollama lists a model under: "llama3.2" is "llama3.2:latest"."""
    return model if ":" in model else f"{model}:latest"


def _is_loaded(model: str) -> bool:
    return any(m.model == _tag(model) for m in ollama.ps().models)


def runtime(model: str | None = None) -> dict[str, str]:
    """What produces the replies besides the model's name, for run records: Ollama's
    version, and the exact model build (digest, size, quantization). A tag like
    "llama3.2" can point to a new build after `ollama pull`, and a new Ollama can change
    replies, so a run notes both. Anything that can't be read is left empty.
    """
    model = model or MODEL
    tag = _tag(model)
    return {
        # The Python client has no call for the server's version; its HTTP client does.
        "ollama_version": _read(lambda: ollama.Client()._client.get("/api/version").json()["version"]),
        "model_digest": _read(lambda: next(m.digest[:12] for m in ollama.list().models if m.model == tag)),
        "parameter_size": _read(lambda: ollama.show(model).details.parameter_size),
        "quantization": _read(lambda: ollama.show(model).details.quantization_level),
    }


def _read(get) -> str:
    """get() as text, or "" if it fails: a run record notes what it can, it never stops a run."""
    try:
        return str(get() or "")
    except Exception:
        return ""


def classify(question: str, model: str | None = None) -> str:
    """Returns "other" if the model says the message isn't a question about the data, else "data".

    Anything but a clear OTHER counts as "data": a misrouted data question would lose a
    real answer, while a misrouted greeting only gets an odd one.
    """
    messages = [{"role": "system", "content": CLASSIFY_SYSTEM}]
    for example, answer in CLASSIFY_EXAMPLES:
        messages += [{"role": "user", "content": example}, {"role": "assistant", "content": json.dumps({"route": answer})}]
    messages.append({"role": "user", "content": question})
    response = ollama.chat(model=model or MODEL, messages=messages, options=OPTIONS, format=CLASSIFY_FORMAT, **_extra(model or MODEL))
    try:
        route = json.loads(response["message"]["content"]).get("route", "")
    except (json.JSONDecodeError, AttributeError):
        route = ""
    return "other" if route == "OTHER" else "data"


def decline(question: str, model: str | None = None) -> str:
    """A short, friendly reply saying the message is out of scope, with example questions."""
    return _chat(DECLINE_PROMPT.format(question=question), model).strip()


def _chat(prompt: str, model: str | None = None) -> str:
    """Sends one user message and returns the reply text."""
    response = ollama.chat(model=model or MODEL, messages=[{"role": "user", "content": prompt}], options=OPTIONS, **_extra(model or MODEL))
    return response["message"]["content"]

"""LLM: every call to the language model (Llama on Ollama) and every prompt it gets.

Three jobs, one prompt each:
    classify(question)          -> "data" or "other"   used by the router
    generate(question, context) -> reply with SQL      the main path
    decline(question)           -> short polite reply  for out-of-scope messages

The SQL prompt is the same for every setup; only the context changes. Its reply format
comes from the SQL compiler, which has to parse it.
"""

import json
import os

import ollama

from query.sql_compiler import REPLY_FORMAT

MODEL = os.environ.get("LLM_MODEL", "llama3.2")  # CI sets a smaller one

# Ollama's default context window (2,048-4,096 tokens, depending on the version) is
# smaller than the semantic-layer prompt (~3,000 tokens), and Ollama silently drops the
# start of a prompt that doesn't fit. 8,192 fits every setup with room to spare.
OPTIONS = {"temperature": 0, "num_ctx": 8192}  # temperature 0: same input, same reply, comparable reruns

PROMPT = """Answer the question using this DuckDB database.

{context}

Question: {question}

{reply_format}"""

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


def generate(question: str, context: str) -> str:
    """Returns the model's raw reply to the SQL prompt. Raises if Ollama isn't running or lacks MODEL."""
    return _chat(PROMPT.format(context=context, question=question, reply_format=REPLY_FORMAT))


def classify(question: str) -> str:
    """Returns "other" if the model says the message isn't a question about the data, else "data".

    Anything but a clear OTHER counts as "data": a misrouted data question would lose a
    real answer, while a misrouted greeting only gets an odd one.
    """
    messages = [{"role": "system", "content": CLASSIFY_SYSTEM}]
    for example, answer in CLASSIFY_EXAMPLES:
        messages += [{"role": "user", "content": example}, {"role": "assistant", "content": json.dumps({"route": answer})}]
    messages.append({"role": "user", "content": question})
    response = ollama.chat(model=MODEL, messages=messages, options=OPTIONS, format=CLASSIFY_FORMAT)
    try:
        route = json.loads(response["message"]["content"]).get("route", "")
    except (json.JSONDecodeError, AttributeError):
        route = ""
    return "other" if route == "OTHER" else "data"


def decline(question: str) -> str:
    """A short, friendly reply saying the message is out of scope, with example questions."""
    return _chat(DECLINE_PROMPT.format(question=question)).strip()


def _chat(prompt: str) -> str:
    """Sends one user message and returns the reply text."""
    response = ollama.chat(model=MODEL, messages=[{"role": "user", "content": prompt}], options=OPTIONS)
    return response["message"]["content"]

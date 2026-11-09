"""LLM: turns a question plus context into the model's reply, using Llama on Ollama.

Owns the prompt and the model call. The prompt is the same for every setup; only the
context changes. The reply format comes from the SQL compiler, which has to parse it.
"""

import os

import ollama

from query.sql_compiler import REPLY_FORMAT

MODEL = os.environ.get("LLM_MODEL", "llama3.2")  # CI sets a smaller one

PROMPT = """Answer the question using this DuckDB database.

{context}

Question: {question}

{reply_format}"""


def generate(question: str, context: str) -> str:
    """Returns the model's raw reply. Raises if Ollama isn't running or lacks MODEL."""
    prompt = PROMPT.format(context=context, question=question, reply_format=REPLY_FORMAT)
    response = ollama.chat(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}],
        options={"temperature": 0},  # same input, same reply, so reruns are comparable
    )
    return response["message"]["content"]
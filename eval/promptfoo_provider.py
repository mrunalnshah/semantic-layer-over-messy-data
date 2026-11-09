"""promptfoo provider: lets promptfoo call our system like any other model.

promptfoo calls call_api() once per test, with the question as the prompt. We return the
SQL our system ran, and score.py judges it.
"""

from query.ask import ask


def call_api(prompt: str, options: dict, context: dict) -> dict:
    return {"output": ask(prompt).sql}
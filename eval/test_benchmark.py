"""Benchmark: runs each question in questions.yaml through ask() and reports accuracy.

Fails if accuracy is below MIN_ACCURACY or if the system is down (ask() raises then), so
a weak placeholder passes but a broken one doesn't. Raise MIN_ACCURACY as the system
improves; it then catches regressions.

Run from the project root (-s shows the per-question report):
    uv run pytest eval -s
"""

from pathlib import Path

import yaml

from query.ask import ask
from score import same_result

MIN_ACCURACY = 0.0
CASES = yaml.safe_load((Path(__file__).parent / "questions.yaml").read_text(encoding="utf-8"))


def test_benchmark():
    correct = 0
    for case in CASES:
        question, gold_sql = case["vars"]["question"], case["vars"]["gold_sql"]
        answer = ask(question)
        ok = same_result(answer.sql, gold_sql)
        correct += ok
        print(f"\n{'PASS' if ok else 'FAIL'}  {question}\n      {answer.sql or answer.error}")
    accuracy = correct / len(CASES)
    print(f"\nExecution accuracy: {accuracy:.0%} ({correct}/{len(CASES)})")
    assert accuracy >= MIN_ACCURACY
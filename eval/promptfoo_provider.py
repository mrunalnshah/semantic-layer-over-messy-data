"""promptfoo provider that replays a saved benchmark run instead of calling the LLM.

Each provider in the generated config points at one run file (results/runs/*.json). For
each test, it returns the SQL that architecture ran for that case, followed by a verdict
line that promptfoo_assert.py turns into pass/fail. Nothing is recomputed: the verdict is
the one run.py recorded, so promptfoo and REPORT.md can't disagree.
"""

import json
from functools import cache
from pathlib import Path

VERDICT_PREFIX = "-- verdict: "


@cache
def _results(run_file: str) -> dict[str, dict]:
    run = json.loads(Path(run_file).read_text(encoding="utf-8"))
    return {r["id"]: r for r in run["results"]}


def call_api(prompt: str, options: dict, context: dict) -> dict:
    results = _results(options["config"]["run_file"])
    case_id = (context.get("vars") or {}).get("id")
    result = results.get(case_id) or next((r for r in results.values() if r["question"] == prompt), None)
    if result is None:
        return {"output": f"{VERDICT_PREFIX}MISSING (case not in this run)"}
    verdict = "PASS" if result["passed"] else f"FAIL {result['error_type']}: {result['detail']}"
    return {
        "output": f"{result['sql'] or '(no SQL)'}\n\n{VERDICT_PREFIX}{verdict}",
        "tokenUsage": {"prompt": result["prompt_tokens"], "completion": result["reply_tokens"],
                       "total": result["prompt_tokens"] + result["reply_tokens"]},
        "latencyMs": int(result["total_seconds"] * 1000),
        "metadata": {"rows_head": result["rows_head"], "row_count": result["row_count"],
                     "expected_row_count": result["expected_row_count"]},
    }

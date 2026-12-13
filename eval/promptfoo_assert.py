"""promptfoo assertion: reads the verdict line promptfoo_provider.py appended to the output.

The verdict comes from the saved run (scored by eval/score.py when the run happened);
this only shows it to promptfoo.
"""

VERDICT_PREFIX = "-- verdict: "


def get_assert(output: str, context: dict) -> dict:
    line = next((l for l in reversed(output.splitlines()) if l.startswith(VERDICT_PREFIX)), "")
    verdict = line[len(VERDICT_PREFIX):] or "no verdict recorded"
    passed = verdict == "PASS"
    return {"pass": passed, "score": 1.0 if passed else 0.0, "reason": verdict}

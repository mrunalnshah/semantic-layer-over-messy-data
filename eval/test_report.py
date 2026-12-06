"""The report's noise check: questions won and lost against another run, and McNemar's test.
Also the header's model options, which say when the runs used different ones.

No database or LLM needed:
    uv run pytest eval/test_report.py
"""

import pytest

from report import NOISE_P, _against_parent, _options, mcnemar_p, won_lost


@pytest.mark.parametrize("won, lost, p", [
    (9, 0, 2 / 2 ** 9),          # s3 against s2 on the first 100: 9 repaired, none lost
    (5, 2, 2 * 29 / 2 ** 7),     # +3 questions out of 7 flipped: easily luck
    (2, 5, 2 * 29 / 2 ** 7),     # the test is two-sided: a loss is judged like a gain
    (10, 10, 1.0),               # an even split is capped at 1
    (0, 0, 1.0),                 # nothing flipped
])
def test_mcnemar_exact(won, lost, p):
    assert mcnemar_p(won, lost) == pytest.approx(p)


def test_a_clear_gain_is_beyond_noise_and_a_small_one_is_not():
    assert mcnemar_p(9, 0) < NOISE_P
    assert mcnemar_p(5, 2) >= NOISE_P


def run(name, passed, builds_on=None):
    """A minimal run: per-question verdicts, as run.py saves them."""
    results = [{"id": f"q{i:03d}", "passed": p} for i, p in enumerate(passed, 1)]
    return {"architecture": {"name": name, "builds_on": builds_on},
            "summary": {"accuracy": sum(passed) / len(passed)}, "results": results}


def test_won_and_lost_count_only_the_questions_that_flipped():
    old = run("s2", [True, True, False, False, True])
    new = run("s3", [True, False, True, True, True], builds_on="s2")
    assert won_lost(new, old) == (2, 1)
    assert won_lost(old, new) == (1, 2)


def test_each_step_is_compared_with_the_step_it_builds_on():
    latest = {"s2": run("s2", [True] * 5 + [False] * 10),
              "s3": run("s3", [True] * 14 + [False], builds_on="s2"),
              "s1": run("s1", [True] * 5 + [False] * 10)}  # builds on nothing in this group
    table = _against_parent(sorted(latest), latest)
    rows = [line for line in table if line.startswith("| s")]
    assert rows == ["| s3 | s2 | +60.0 pts | 9 | 0 | 0.0039 | beyond noise |"]


def test_the_header_names_the_options_and_says_when_runs_used_different_ones():
    same = {"s0": {"model": {"options": {"seed": 42}}}, "s1": {"model": {"options": {"seed": 42}}}}
    assert _options(["s0", "s1"], same) == ('options `{"seed": 42}`', [])
    capped = {**same, "s4": {"model": {"options": {"seed": 42, "num_predict": 2048}}}}
    header, note = _options(["s0", "s1", "s4"], capped)
    assert header == "options differ (below)"
    assert '`{"seed": 42}` for s0, s1; `{"seed": 42, "num_predict": 2048}` for s4' in note[0]

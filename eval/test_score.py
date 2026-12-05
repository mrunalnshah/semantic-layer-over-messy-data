"""The scoring rule, one example per promise in score.py's docstring.

No database or LLM needed:
    uv run pytest eval/test_score.py
"""

from datetime import date, datetime
from decimal import Decimal

import pytest

from score import compare, compare_parts, to_json_value


def passes(expected_rows, actual_rows, expected_columns=None, actual_columns=None, ordered=False) -> bool:
    expected_columns = expected_columns or [f"e{i}" for i in range(len(expected_rows[0]) if expected_rows else 1)]
    actual_columns = actual_columns or [f"a{i}" for i in range(len(actual_rows[0]) if actual_rows else 1)]
    return compare(expected_columns, expected_rows, actual_columns, actual_rows, ordered).passed


@pytest.mark.parametrize("expected, actual, same", [
    (19028339, 19028339, True),
    (19028339, 19028340, False),            # a count off by one is wrong
    (19028339, 19028340.0, False),          # ... also when it came back as a float
    (97.5312, 97.53, True),                 # the less precise side sets the precision
    (97.5312, 97.5, True),
    (97.5312, 97.6, False),
    (97.5, 97, False),                      # a whole number must be exact
    (97.5, 0.975, False),                   # a percentage is not a fraction
    (0.97531, 0.98, True),
    (1.2252490806886995, 1.2252490520477295, True),   # float32 (REAL) noise
    (93.3120489392164, 93.31204223632812, True),      # float32, several roundings
    (30, 30.000001192092896, True),                   # float32 noise around a whole number
    (1.2252490806886995, 1.2252590806886995, False),  # a real difference, 1e-5
    (0, 5e-7, False),                       # near zero, noise is absolute and tiny
    (Decimal("2.04541"), 2.0454, True),     # DECIMAL and float compare as numbers
    ("2024", 2024, True),                   # number types don't matter
    (2024, 2024.0, True),
])
def test_numbers(expected, actual, same):
    assert passes([(expected,)], [(actual,)]) is same


def test_rows_must_match_in_number():
    assert not passes([(1,), (2,)], [(1,)])
    assert not passes([(1,)], [(1,), (1,)])
    assert passes([], [])


def test_row_order_counts_only_when_ordered():
    assert passes([("a", 1), ("b", 2)], [("b", 2), ("a", 1)])
    assert not passes([("a", 1), ("b", 2)], [("b", 2), ("a", 1)], ordered=True)


def test_column_names_order_and_extra_columns_dont_count():
    assert passes([("TX", 10)], [(10, "TX")], ["state", "n"], ["count", "state_code"])
    assert passes([("TX", 10)], [("Texas", "TX", 10)])
    assert not passes([("TX", 10)], [("TX",)])               # a missing column is wrong


def test_text_dates_and_missing_values():
    assert passes([("EQUIFAX, INC.",)], [("EQUIFAX,  INC. ",)])   # whitespace only
    assert not passes([("EQUIFAX, INC.",)], [("Equifax",)])
    assert passes([(date(2024, 1, 5),)], [(datetime(2024, 1, 5),)])
    assert passes([("2024-01-05",)], [(date(2024, 1, 5),)])
    assert passes([(None,)], [(None,)])
    assert not passes([(None,)], [(0,)])
    assert not passes([(True,)], [(1,)])


def test_several_parts_each_need_a_matching_result():
    count = (["n"], [(24458,)], False)
    top_issues = (["issue"], [("Managing an account",), ("Fees",), ("Closing",)], False)
    one_result = [(["issue", "n"], [("Managing an account", 9), ("Fees", 8), ("Closing", 7)])]
    assert [m.passed for m in compare_parts([count, top_issues], one_result)] == [False, True]
    # one result can answer several parts: the total rides along as an extra column
    assert all(m.passed for m in compare_parts([(["n"], [(5,)], False), (["c"], [("Block",)], False)],
                                               [(["company", "total"], [("Block", 5)])]))
    # with several results, each part takes the one that matches it
    assert all(m.passed for m in compare_parts([count, top_issues], [(["x"], [(24458,)]), one_result[0]]))
    assert compare_parts([count], [])[0].detail == "no result"


def test_nan_means_no_value_like_null():
    nan = float("nan")
    assert passes([(None,)], [(nan,)])                     # 0/0 (a share of nothing) is no value
    assert passes([(to_json_value(nan),)], [(nan,)])       # and survives freezing
    assert passes([(to_json_value(float("inf")),)], [(float("inf"),)])
    assert not passes([(None,)], [(0.0,)])


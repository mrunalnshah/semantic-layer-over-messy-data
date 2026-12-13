"""What "correct" means, defined once for every runner (eval/run.py, pytest, promptfoo).

Execution accuracy against a frozen answer: an architecture's SQL is correct if its result
holds the same rows as the gold SQL's frozen result. The rule is strict about substance
and lenient about presentation:

    must match     the number of rows, and every value in them
    may differ     row order (unless the case says `ordered: true`), column names, column
                   order, extra columns beyond the ones the gold SQL returns, number types
                   (2024 vs 2024.0 vs '2024'), dates vs midnight timestamps, whitespace
                   inside text, and decimals beyond the precision either side shows

Numbers: integers must be equal. Otherwise they must agree to the precision of the less
precise one, so 97.53 matches a frozen 97.5312 (both say 97.53) and 0.98 matches 0.97531,
but 97 never matches 97.5 and 97.5 never matches 0.975: a percentage is not a fraction.
Differences below one part in a million are float noise and always match: SQL that
computes in FLOAT/REAL (single precision) is only that exact, although its values print
with 16 digits (1.2252490520477295 for 1.2252490806886995). NULL and NaN (what DuckDB
gives for 0/0, e.g. a share of no complaints) both mean "no value" and match each other.

A question with several parts ("how many..., and which 3...?") has a frozen answer per
part. Each part is matched against every result the answer has, by the same rule, and is
answered when one of them matches; one result may answer several parts (a total can ride
along as an extra column). The question passes only when every part is answered.

ERROR_TYPES names every way an answer can fail; run.py records one per question.
"""

import itertools
import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal

# Every outcome a question can have, in the order reports list them.
ERROR_TYPES = {
    "no_sql": "the LLM's reply contained no SQL",
    "parse_error": "the SQL doesn't parse",
    "not_one_statement": "more or fewer than one SQL statement",
    "not_read_query": "not a read-only query (e.g. DELETE, CREATE)",
    "table_function": "reads a file or table function instead of a table",
    "unknown_table": "names a table the architecture doesn't have",
    "unknown_column": "names a column its tables don't have",
    "execution_error": "DuckDB rejected the query (types, functions, syntax)",
    "timeout": "the query ran past the time limit",
    "out_of_scope": "the plan said no part can be answered from the data",
    "wrong_result": "ran, but the result differs from the frozen answer",
    "missing_parts": "a question with several parts: the result answered some of them, not all",
}

MAX_COLUMN_ASSIGNMENTS = 5000  # ways to line up actual columns with gold columns before giving up
FLOAT_NOISE = 1e-6             # relative difference below which two numbers are the same (float32 is ~1e-7 exact)
ZERO_NOISE = 1e-9              # absolute floor of that noise, for numbers near zero


@dataclass
class Match:
    passed: bool
    detail: str  # "exact", "extra_columns", or why it failed


def compare(expected_columns: list[str], expected_rows: list, actual_columns: list[str], actual_rows: list,
            ordered: bool = False) -> Match:
    """Compares an actual result with a frozen one under the rules in the module docstring."""
    expected = [tuple(_normalize(v) for v in row) for row in expected_rows]
    actual = [tuple(_normalize(v) for v in row) for row in actual_rows]
    if len(actual) != len(expected):
        return Match(False, f"row count: expected {len(expected)}, got {len(actual)}")
    width, actual_width = len(expected_columns), len(actual_columns)
    if actual_width < width:
        return Match(False, f"columns: expected {width}, got {actual_width}")
    if not expected:
        return Match(True, "exact")
    for count, assignment in enumerate(itertools.permutations(range(actual_width), width)):
        if count >= MAX_COLUMN_ASSIGNMENTS:
            break
        projected = [tuple(row[i] for i in assignment) for row in actual]
        if _same_rows(expected, projected, ordered):
            return Match(True, "exact" if actual_width == width else "extra_columns")
    return Match(False, "values differ")


def compare_parts(expected: list[tuple[list[str], list, bool]], actual: list[tuple[list[str], list]]) -> list[Match]:
    """One Match per expected part, given as (columns, rows, ordered): the first of the
    actual results, given as (columns, rows), that matches it; else why the first one
    didn't (or "no result" when there is none)."""
    matches = []
    for columns, rows, ordered in expected:
        tries = [compare(columns, rows, actual_columns, actual_rows, ordered) for actual_columns, actual_rows in actual]
        matches.append(next((m for m in tries if m.passed), tries[0] if tries else Match(False, "no result")))
    return matches


def _same_rows(expected: list[tuple], actual: list[tuple], ordered: bool) -> bool:
    if ordered:
        return all(_same_row(e, a) for e, a in zip(expected, actual))
    # Pair rows greedily inside buckets of identical non-numeric values (numbers need the
    # tolerant comparison, so they can't be part of an exact key).
    buckets: dict[tuple, list[tuple]] = {}
    for row in actual:
        buckets.setdefault(_text_key(row), []).append(row)
    for row in expected:
        candidates = buckets.get(_text_key(row), [])
        for i, candidate in enumerate(candidates):
            if _same_row(row, candidate):
                del candidates[i]
                break
        else:
            return False
    return True


def _text_key(row: tuple) -> tuple:
    return tuple(v if not isinstance(v, (int, float)) or isinstance(v, bool) else "#" for v in row)


def _same_row(expected: tuple, actual: tuple) -> bool:
    return all(_same_value(e, a) for e, a in zip(expected, actual))


def _same_value(expected, actual) -> bool:
    numeric = (int, float)
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected is actual
    if isinstance(expected, numeric) and isinstance(actual, numeric):
        return _same_number(expected, actual)
    return expected == actual


def _same_number(a: float, b: float) -> bool:
    """Equal integers, or equal to the precision the less precise side shows, give or take
    float noise. A whole number on one side must be matched exactly, up to that noise."""
    if math.isnan(a) or math.isnan(b):
        return math.isnan(a) and math.isnan(b)
    if isinstance(a, int) and isinstance(b, int):
        return a == b  # counts and other integers: off by one is wrong
    noise = max(FLOAT_NOISE * max(abs(a), abs(b)), ZERO_NOISE)
    digits = min(_decimals(a), _decimals(b))
    if digits == 0:
        return abs(a - b) <= noise
    return abs(a - b) <= 0.5 * 10 ** -digits + noise


def _decimals(x: float) -> int:
    """Digits after the decimal point in x's shortest representation (0 for whole numbers)."""
    if isinstance(x, int) or float(x).is_integer():
        return 0
    exponent = Decimal(repr(float(x))).as_tuple().exponent
    return -exponent if isinstance(exponent, int) and exponent < 0 else 0


def _normalize(value):
    """One comparable form per value: numbers as int or float, text trimmed with single
    spaces, numeric-looking text as a number, dates as ISO text, None as None."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, (float, Decimal)):
        number = float(value)
        if math.isnan(number):
            return None  # 0/0: no value, like NULL
        if math.isinf(number):
            return "inf" if number > 0 else "-inf"  # as to_json_value stores it
        return int(number) if number.is_integer() and abs(number) < 2**53 else number
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time(0) else value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, str):
        text = " ".join(value.split())
        try:
            return _normalize(Decimal(text)) if text and text.lstrip("+-").replace(".", "", 1).isdigit() else text
        except ArithmeticError:
            return text
    return str(value)


def to_json_value(value):
    """A result value as JSON can store it (frozen answers and run records)."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, (float, Decimal)):
        number = float(value)
        if math.isnan(number):
            return None  # 0/0 has no value; JSON has no NaN
        return number if math.isfinite(number) else str(number)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    return str(value)

# natpy-test: kind=case expect=run
# summary: int(s)/float(s) on a non-nullable str argument parse the string
#   the way CPython's own int(str)/float(str) do (leaf runtime intrinsic,
#   natpy_rt/numeric.h's natpy_parse_int/natpy_parse_float); bool(s) is
#   plain CPython-style truthiness (any non-empty str is true, even "False")
#   via str's own __bool__, not a parse.
# exercises: runtime/python/natpy_stdlib/json.py (float("inf") is now usable
#   for a non-finite literal, no more `1e300 * 1e300` runtime-overflow
#   workaround needed) and known-gaps.md's "float literal token evaluating
#   to infinity crashes the AST bridge" entry, whose only reason to exist
#   was the previous lack of a float()-from-string parse path.
from __future__ import annotations
from test_registry import ITestRegistry


def test_int_from_str() -> None:
    assert int("42") == 42
    assert int("-7") == -7
    assert int("+7") == 7
    assert int("  10  ") == 10
    assert int("1_000") == 1000
    assert int("0") == 0
    assert int("-0") == 0
    assert int(" +5") == 5


def test_int_from_str_raises() -> None:
    bad: list[str] = ["abc", "", "1.5", "12x", "_1", "1_", "1__0"]
    for b in bad:
        raised: bool = False
        try:
            int(b)
        except ValueError:
            raised = True
        assert raised


def test_float_from_str() -> None:
    assert float("3.14") == 3.14
    assert float("-2.5e3") == -2500.0
    assert float("inf") > 0.0
    assert float("-inf") < 0.0
    assert float("Infinity") > 0.0
    x: float = float("nan")
    assert x != x
    assert float("  1.0  ") == 1.0
    assert float("1_000.5") == 1000.5
    assert float(".5") == 0.5
    assert float("5.") == 5.0
    assert float("1e400") > 0.0


def test_float_from_str_raises() -> None:
    bad: list[str] = ["abc", ""]
    for b in bad:
        raised: bool = False
        try:
            float(b)
        except ValueError:
            raised = True
        assert raised


def test_bool_from_str() -> None:
    assert bool("") == False
    assert bool("a") == True
    assert bool("False") == True
    assert bool("0") == True
    assert bool("  ") == True


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_int_from_str, test_int_from_str.__name__)
    registry.add_test_method(test_int_from_str_raises, test_int_from_str_raises.__name__)
    registry.add_test_method(test_float_from_str, test_float_from_str.__name__)
    registry.add_test_method(test_float_from_str_raises, test_float_from_str_raises.__name__)
    registry.add_test_method(test_bool_from_str, test_bool_from_str.__name__)

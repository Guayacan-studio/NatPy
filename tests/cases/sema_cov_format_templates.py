# natpy-test: kind=case expect=run
# summary: str.format() on a literal template: what CPython rejects when the call runs raises the same error here
# exercises: 02-runtime-library/strings.md §8
from __future__ import annotations

from collections.abc import Callable

from test_registry import ITestRegistry


class Named:
    name: str = "n"


def outcome(call: Callable[[], str]) -> str:
    try:
        return call()
    except (ValueError, IndexError, KeyError) as e:
        return type(e).__name__


def test_well_formed_templates() -> None:
    assert "}}".format(1) == "}"
    assert "{{".format(1) == "{"
    assert "{{x".format(1) == "{x"
    assert "{:{}}".format(1, 5) == "    1"
    assert "{0!r}".format("a") == "'a'"
    assert "{0!s}".format("a") == "a"
    assert "{0!a}".format("é") == "'\\xe9'"
    assert "{0!r:>5}".format("a") == "  'a'"
    assert "{0:}".format(1) == "1"
    assert "{0:{1}}".format(1, 4) == "   1"
    assert "{0:{k}}".format(1, k=3) == "  1"
    assert "{0[a.b]}".format({"a.b": 1}) == "1"
    assert "{0[1]}{0[0]}".format([1, 2]) == "21"
    assert "{0[0][1]}".format([[1, 2]]) == "2"
    assert "{0[0].name}".format([Named()]) == "n"


def test_malformed_templates_raise_when_they_run() -> None:
    assert outcome(lambda: "{0-1}".format(1)) == "KeyError"
    assert outcome(lambda: "{0}{}".format(1, 2)) == "ValueError"
    assert outcome(lambda: "{}{0}".format(1, 2)) == "ValueError"
    assert outcome(lambda: "{}{}".format(1)) == "IndexError"
    assert outcome(lambda: "{1}".format(1)) == "IndexError"
    assert outcome(lambda: "{0:{1}}".format(1)) == "IndexError"
    assert outcome(lambda: "{:{}}".format(1)) == "IndexError"
    assert outcome(lambda: "{:{:{}}}".format(1, 5, 2)) == "ValueError"
    assert outcome(lambda: "}".format(1)) == "ValueError"
    assert outcome(lambda: "}x".format(1)) == "ValueError"
    assert outcome(lambda: "{".format(1)) == "ValueError"
    assert outcome(lambda: "{a{b}".format(1)) == "ValueError"
    assert outcome(lambda: "{0".format(1)) == "ValueError"
    assert outcome(lambda: "{0!".format(1)) == "ValueError"
    assert outcome(lambda: "{0!r".format(1)) == "ValueError"
    assert outcome(lambda: "{0!z}".format(1)) == "ValueError"
    assert outcome(lambda: "{0!rx}".format(1)) == "ValueError"
    assert outcome(lambda: "{0:".format(1)) == "ValueError"
    assert outcome(lambda: "{0:>3".format(1)) == "ValueError"
    assert outcome(lambda: "{0:{1".format(1, 2)) == "ValueError"
    assert outcome(lambda: "{z}".format(1)) == "KeyError"
    assert outcome(lambda: "{ }".format(1)) == "KeyError"
    assert outcome(lambda: "{1234567890123456789}".format(1)) == "IndexError"
    assert outcome(lambda: "{0:{z}}".format(1)) == "KeyError"
    assert outcome(lambda: "a{".format(1)) == "ValueError"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_well_formed_templates, test_well_formed_templates.__name__)
    registry.add_test_method(
        test_malformed_templates_raise_when_they_run, test_malformed_templates_raise_when_they_run.__name__
    )

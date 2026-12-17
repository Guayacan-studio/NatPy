# natpy-test: kind=case expect=run
# summary: an `and`/`or` chain evaluated only for its truth value (an `if`/`while`/`assert`/ternary/
#   comprehension-`if` test, a `not` operand, the argument of `bool(...)`) tests each operand's own truthiness -- a list's length, a
#   nullable attribute's None-ness, a str's emptiness -- and narrows as usual, instead of the truthiness of the
#   operands' value-preserving join; each operand's `__bool__` runs once
# exercises: 03-semantics/dunder-methods.md, 01-type-system/nullability.md
from __future__ import annotations

from test_registry import ITestRegistry


class Thing:
    pass


class Host:
    __f: Thing | None

    def __init__(self, f: Thing | None) -> None:
        self.__f = f

    def index_of_focus(self, xs: list[Thing]) -> int:
        if xs and self.__f:
            return xs.index(self.__f)
        return -1

    def unfocused(self, xs: list[Thing], reverse: bool) -> int:
        if xs and not self.__f and reverse:
            return 1
        return -1

    def neither(self, xs: list[Thing]) -> bool:
        return not (xs and self.__f)


class Tool:
    kind: int
    tier: int

    def __init__(self, kind: int, tier: int) -> None:
        self.kind = kind
        self.tier = tier


def gloves(t: Tool | None) -> bool:
    return bool(t and t.kind == 2 and t.tier >= 1)


class Counted:
    calls: list[int]
    value: bool

    def __init__(self, value: bool, calls: list[int]) -> None:
        self.value = value
        self.calls = calls

    def __bool__(self) -> bool:
        self.calls.append(1)
        return self.value


def pick(s: str, xs: list[int]) -> bool:
    return True if (s or xs) else False


def drain(xs: list[int], stop: Thing | None) -> int:
    n = 0
    while xs and stop:
        xs.pop()
        n += 1
    return n


def test_list_and_nullable_attribute() -> None:
    t = Thing()
    xs = [Thing(), t]
    assert Host(t).index_of_focus(xs) == 1
    assert Host(None).index_of_focus(xs) == -1
    assert Host(t).index_of_focus([]) == -1
    assert Host(None).unfocused(xs, True) == 1
    assert Host(t).unfocused(xs, True) == -1
    assert Host(None).neither(xs)
    assert not Host(t).neither(xs)
    assert Host(t).neither([])


def test_ternary_and_while() -> None:
    assert not pick("", [])
    assert pick("a", [])
    assert pick("", [1])
    assert drain([1, 2, 3], Thing()) == 3
    assert drain([1, 2, 3], None) == 0


def test_comprehension_and_assert() -> None:
    rows = [[1], [], [2, 3]]
    kept = [r for r in rows if r and len(r) > 1]
    assert kept == [[2, 3]]
    s = ""
    assert not (s and rows)


def test_bool_dunder_runs_once() -> None:
    calls: list[int] = []
    a = Counted(True, calls)
    b = Counted(False, calls)
    if a and b:
        assert False
    assert len(calls) == 2
    if a or b:
        pass
    assert len(calls) == 3


def test_bool_call_of_a_chain() -> None:
    assert not gloves(None)
    assert not gloves(Tool(1, 1))
    assert not gloves(Tool(2, 0))
    assert gloves(Tool(2, 1))
    s = ""
    assert not bool(s or [])
    assert bool(Tool(1, 1) or s)
    calls: list[int] = []
    assert not bool(Counted(True, calls) and Counted(False, calls))
    assert len(calls) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_list_and_nullable_attribute, test_list_and_nullable_attribute.__name__)
    registry.add_test_method(test_ternary_and_while, test_ternary_and_while.__name__)
    registry.add_test_method(test_comprehension_and_assert, test_comprehension_and_assert.__name__)
    registry.add_test_method(test_bool_dunder_runs_once, test_bool_dunder_runs_once.__name__)
    registry.add_test_method(test_bool_call_of_a_chain, test_bool_call_of_a_chain.__name__)

# natpy-test: kind=case expect=run
# summary: the value of a ternary or an `or`/`and` chain is the branch that decided it, whatever the
#   branches' types: an `int` and a `float` (or a `str`) join to an `object` holding the branch as it is,
#   so `n or 2.5` is `2.5` or the `int` itself, never a `bool`; a `None` operand only makes the result
#   nullable, in any position. Into a typed slot -- a return, an annotated local, an argument, a field,
#   a fixed tuple -- every branch converts to the slot's type, as each would on its own.
#   A display inside a generic body is built with the body's own type parameters.
# exercises: 02-runtime-library/tuple.md, 03-semantics/operators-dunders.md

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from test_registry import ITestRegistry


def as_float(a: int, b: float, c: bool) -> float:
    return a if c else b


def first_true(a: int, b: float) -> float:
    return a or b


def scaled(v: float) -> float:
    return v * 2


def pair(c: bool) -> tuple[float, float]:
    return (1, 2) if c else (1.5, 2.5)


def maybe_scale(v: int | None, c: bool) -> float | None:
    return v if c else 0.5


@dataclass
class Gauge:
    level: float


def test_ternaries_into_slots() -> None:
    assert as_float(1, 2.5, True) == 1.0
    assert as_float(1, 2.5, False) == 2.5
    assert scaled(3 if len("ab") == 2 else 0.5) == 6.0
    x: float = 4 if len("a") == 1 else 0.25
    assert x == 4.0
    g = Gauge(7 if x > 0 else 0.5)
    g.level = 0.75 if x < 0 else 3
    assert g.level == 3.0
    assert pair(True) == (1.0, 2.0)
    assert pair(False) == (1.5, 2.5)
    t: tuple[float, float] = (5, 6) if x > 0 else (0.5, 0.5)
    assert t[0] + t[1] == 11.0
    assert maybe_scale(4, True) == 4.0
    assert maybe_scale(None, True) is None
    assert maybe_scale(None, False) == 0.5


def test_ternary_values() -> None:
    n = 3
    joined = n if n > 5 else 2.5
    print(joined)
    joined = n if n < 5 else 2.5
    print(joined)
    named = n if n > 5 else "few"
    print(named)
    maybe: str | None = None
    either = n if n > 5 else maybe
    print(either)
    maybe = "set"
    either = n if n > 5 else maybe
    print(either)
    opt: int | None = 7
    other = opt if n > 1 else "x"
    print(other)


def test_or_and_values() -> None:
    zero = 0
    some = 4
    print(zero or 2.5, some or 2.5, zero and 2.5, some and 2.5)
    print(zero or "none", some or "none")
    print(zero or None, some or None, None or some)
    assert first_true(0, 1.5) == 1.5
    assert first_true(2, 1.5) == 2.0
    blank = ""
    print(blank or 0, blank or 0.5, "s" and 1)
    v: float = zero or 0.5
    assert v == 0.5
    v = some or 0.5
    assert v == 4.0
    w: float | None = zero or None
    assert w is None
    nothing = None or None
    print(nothing)


def add_one(x: int) -> int:
    return x + 1


def add_two(x: int) -> int:
    return x + 2


def call_or(cb: Callable[[int], int] | None) -> int:
    other: Callable[[int], int] = add_two
    chosen = cb or other
    return chosen(1)


def spread[V](v: V) -> int:
    optional: dict[str, V | None] = {"a": v}
    rows: list[Sequence[V]] = [[v], (v, v)]
    nested: list[list[V | None]] = [[v], [None]]
    return len(optional) + len(rows[1]) + len(nested)


def pick(b: bool, n: int | None) -> float:
    v: float = (n or 7) if b else 2
    return v


def test_nested_branches_into_a_slot() -> None:
    assert pick(True, None) == 7.0
    assert pick(True, 3) == 3.0
    assert pick(False, 3) == 2.0


def test_or_of_callables() -> None:
    print(call_or(None), call_or(add_one))


def test_displays_in_generic_bodies() -> None:
    print(spread(1), spread("a"))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_ternaries_into_slots, test_ternaries_into_slots.__name__)
    registry.add_test_method(test_ternary_values, test_ternary_values.__name__)
    registry.add_test_method(test_or_and_values, test_or_and_values.__name__)
    registry.add_test_method(test_nested_branches_into_a_slot, test_nested_branches_into_a_slot.__name__)
    registry.add_test_method(test_or_of_callables, test_or_of_callables.__name__)
    registry.add_test_method(test_displays_in_generic_bodies, test_displays_in_generic_bodies.__name__)

# natpy-test: kind=case expect=run
# summary: containers find an element by identity before its __eq__, deepcopy keeps sharing and cycles and refuses to
#   slice a subclass, one generator given to two readers, exact int division, IntEnum subscripts, returned ternaries of
#   None calls, orderings and equality with empty displays, lambdas called where they are written
# exercises: 02-runtime-library/collections.md, 03-semantics/operators-dunders.md, 03-semantics/control-flow.md, 05-stdlib/scope-triage.md
from __future__ import annotations

import copy
from collections.abc import Iterator
from dataclasses import asdict, astuple, dataclass, field, replace
from enum import IntEnum

from test_registry import ITestRegistry


class Never:
    def __eq__(self, o: object) -> bool:
        return False

    def __hash__(self) -> int:
        return 1


def test_identity_before_eq() -> None:
    k = Never()
    xs = [k]
    assert k in xs and xs.index(k) == 0 and xs.count(k) == 1 and xs == [k] and k in (k,) and (k, 1) == (k, 1)
    assert k in {k} and {k: 1}.get(k) == 1 and {1: k} == {1: k} and [xs] == [xs]
    assert not k == k and k != k and Never() not in xs


@dataclass
class Node:
    v: int
    kids: list[Node] = field(default_factory=list)


@dataclass
class Shape:
    x: int


@dataclass
class Circle(Shape):
    r: int = 5


def test_deepcopy_and_replace() -> None:
    a = [1]
    m = copy.deepcopy([a, a])
    m[0].append(2)
    assert m == [[1, 2], [1, 2]] and m[0] is m[1] and a == [1]
    n = Node(1)
    n.kids.append(n)
    c = copy.deepcopy(n)
    assert c is not n and c.kids[0] is c and c.v == 1
    assert replace(Shape(1), x=3) == Shape(3) and asdict(Shape(4)) == {"x": 4} and astuple(Circle(1)) == (1, 5)
    circles: list[Shape] = [Circle(2, 9)]
    first = circles[0]
    assert isinstance(first, Circle) and replace(first, x=3).r == 9 and copy.deepcopy(first) == Circle(2, 9)


def count(n: int) -> Iterator[int]:
    for i in range(n):
        yield i


def take(g: Iterator[int]) -> int:
    return next(g, -1)


def test_generator_given_twice() -> None:
    g = count(9)
    assert take(g) == 0 and take(g) == 1 and next(g, -1) == 2
    h = count(4)
    assert list(zip(h, h)) == [(0, 1), (2, 3)]
    k = count(9)
    assert [take(k) for _ in range(3)] == [0, 1, 2]


class Slot(IntEnum):
    ONE = 1
    TWO = 2


def test_numbers() -> None:
    y = 9007199254740993
    big = 9223372036854775807
    assert repr(1 / y) == "1.1102230246251564e-16" and repr(3 / y) == "3.330669073875469e-16" and y / 1 == 9007199254740992.0
    assert big / big == 1.0 and -big / 3 == -3.0744573456182584e18 and repr((big - 1) / big) == "1.0" and 7 / 2 == 3.5
    assert round(True) == 1 and f"{float('inf'):012,}" == "000000000inf" and f"{float('nan'):08,.1f}" == "00000nan"
    xs = [3, 4, 5]
    s = Slot.TWO
    assert xs[Slot.ONE] == 4 and xs[s] == 5 and "ab"[Slot.ONE] == "b"


LOG: list[str] = []


def log(t: str) -> None:
    LOG.append(t)


def maybe_log(k: int) -> None:
    return log("yes") if k else None


def optional_items() -> Iterator[Node | None]:
    yield Node(1)
    yield None


def first_flag(flags: list[bool]) -> str:
    v = [f for f in flags]
    return repr(v[0]) + str(v[1]) + f"{v[0]}"


def test_flags_are_bools() -> None:
    assert first_flag([False, True]) == "FalseTrueFalse"
    w = [n > 1 for n in range(3)]
    assert repr(w[2]) == "True" and [w[1]] == [False]


def maybe_numbers() -> Iterator[int | None]:
    yield 1
    yield None


def seen(text: str, n: int) -> str:
    return f"{text}:{n}"


def test_contents_read_before_later_calls() -> None:
    xs = [1, 2, 3]
    assert (xs == [1, 2, 3], xs.pop(), xs.pop()) == (True, 3, 2)
    ys = [1, 2, 3]
    assert (2 in ys, ys + [0], ys.pop(), ys.pop()) == (True, [1, 2, 3, 0], 3, 2) and ys == [1]
    zs = [1, 2, 3]
    assert seen(f"{zs}", zs.pop() + zs.pop()) == "[1, 2, 3]:5"
    b = zs.append(9) is None
    assert b and zs == [1, 9] and list(maybe_numbers()) == [1, None]


def test_displays_and_calls() -> None:
    maybe_log(1)
    maybe_log(0)
    assert LOG == ["yes"] and (lambda p, q: p + q)(1, 2) == 3
    es: set[int] = set()
    assert [] < [0] and [1] > [] and not [] < [] and es == set() and {} == {} and not {1: 2} == dict()
    assert sorted([(1, None), (0, None)], key=lambda t: t[0])[0][0] == 0
    assert [z is None for z in optional_items()] == [False, True]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_identity_before_eq, test_identity_before_eq.__name__)
    registry.add_test_method(test_deepcopy_and_replace, test_deepcopy_and_replace.__name__)
    registry.add_test_method(test_generator_given_twice, test_generator_given_twice.__name__)
    registry.add_test_method(test_numbers, test_numbers.__name__)
    registry.add_test_method(test_flags_are_bools, test_flags_are_bools.__name__)
    registry.add_test_method(test_displays_and_calls, test_displays_and_calls.__name__)

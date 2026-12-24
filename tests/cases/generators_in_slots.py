# natpy-test: kind=case expect=run
# summary: a generator held where an Iterator is expected: a module variable, a ClassVar, a class-body value, a parameter
#   and dataclass default, a display, a ternary arm and an unpacked display
# exercises: 03-semantics/control-flow.md
from __future__ import annotations

import itertools
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import ClassVar

from test_registry import ITestRegistry


def upto(n: int, stop: int = 1000) -> Iterator[int]:
    while n < stop:
        yield n
        n += 1


COUNT: Iterator[int] = itertools.count(5)
UPTO: Iterator[int] = upto(7)


class Order:
    _ids: ClassVar[Iterator[int]] = itertools.count(1000)
    _own: ClassVar[Iterator[int]] = upto(3)
    shared: Iterator[int] = upto(50)
    maybe: Iterator[int] | None = upto(60)
    id: int

    def __init__(self) -> None:
        self.id = next(Order._ids)


def take(a: int, it: Iterator[int] = upto(100), jt: Iterator[int] = itertools.count(1), k: Iterator[int] | None = upto(9)) -> int:
    return a + next(it) + next(jt) + (next(k) if k is not None else 0)


def take_kw(*, it: Iterator[int] = upto(200)) -> int:
    return next(it)


@dataclass
class Reader:
    a: int
    it: Iterator[int] = upto(400)


def paired() -> tuple[Iterator[int], int]:
    return upto(1), 2


def test_defaults_and_class_bodies() -> None:
    assert Order().id == 1000 and Order().id == 1001 and next(Order._own) == 3 and next(Order._own) == 4
    assert next(Order().shared) == 50 and next(Order().shared) == 51
    o = Order()
    assert o.maybe is not None and next(o.maybe) == 60
    assert next(COUNT) == 5 and next(COUNT) == 6 and next(UPTO) == 7
    assert take(1) == 111 and take(1) == 114 and take_kw() == 200 and take_kw() == 201
    assert next(Reader(1).it) == 400 and next(Reader(2).it) == 401


def test_displays_and_ternaries() -> None:
    c = len("ab") > 1
    d: dict[str, Iterator[int]] = {"a": upto(5), "b": itertools.count(6)}
    assert next(d["a"]) == 5 and next(d["b"]) == 6 and next(paired()[0]) == 1
    named: list[tuple[str, Iterable[int]]] = [("a", upto(998))]
    assert [(n, list(g)) for n, g in named] == [("a", [998, 999])]
    maybe: Iterator[int] | None = upto(5) if c else None
    assert maybe is not None and next(maybe) == 5
    either: Iterator[int] = iter([4]) if c else upto(3)
    assert next(either) == 4
    a, b = upto(1), upto(5)
    assert next(a) == 1 and next(b) == 5
    held = {"k": (upto(3), 1)}
    assert next(held["k"][0]) == 3 and held["k"][1] == 1
    q = [upto(1), upto(2)]
    assert next(q[0]) + next(q[1]) == 3
    assert [next(z) for z in (upto(1), itertools.count(9))] == [1, 9]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_defaults_and_class_bodies, test_defaults_and_class_bodies.__name__)
    registry.add_test_method(test_displays_and_ternaries, test_displays_and_ternaries.__name__)

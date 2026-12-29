# natpy-test: kind=case expect=run
# summary: next() of a generator expression that stops at its first item, islice with None and what it leaves in its
#   source, generators shared with a closure, numbers narrowed out of an object, int-or-float operands, None in one of
#   several tuples, self narrowed to a subclass, dataclasses over a field-less base
# exercises: 03-semantics/control-flow.md, 05-stdlib/scope-triage.md, 01-type-system/nullability.md, 01-type-system/dataclasses.md
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from functools import partial
from itertools import count, islice

from test_registry import ITestRegistry


def noisy(log: list[int]) -> Iterator[int]:
    for i in range(4):
        log.append(i)
        yield i


def test_next_of_a_generator_expression() -> None:
    log: list[int] = []
    assert next(i for i in noisy(log) if i > 0) == 1 and log == [0, 1]
    assert next(i for i in count(1) if i > 5) == 6
    assert next((x for x in ["a", "bb"] if len(x) > 1), None) == "bb" and next((x for x in ["a"] if x > "b"), "z") == "z"
    assert next((a, b) for a in range(3) for b in range(3) if a * b == 2) == (1, 2)
    names: list[str | None] = [None, "x"]
    assert next((n for n in names), "d") is None
    raised = False
    try:
        next(x for x in [1] if x > 1)
    except StopIteration:
        raised = True
    assert raised


def test_islice() -> None:
    xs = [1, 2, 3, 4, 5]
    assert list(islice(xs, 2, None)) == [3, 4, 5] and list(islice(xs, 1, None, 2)) == [2, 4] and list(islice(xs, None)) == xs
    assert next(islice(count(), 3, None)) == 3 and list(islice(xs, 2)) == [1, 2] and list(islice(xs, 1, 4, 2)) == [2, 4]
    it = iter(xs)
    assert list(islice(it, 2)) == [1, 2] and next(it) == 3
    raised = 0
    for start, step in [(-1, 1), (0, 0)]:
        try:
            list(islice(xs, start, 3, step))
        except ValueError:
            raised += 1
    assert raised == 2


def nums() -> Iterator[int]:
    yield 1
    yield 2
    yield 3


def play(rng: Iterator[int], a: int) -> int:
    return next(rng) * a


def test_generator_read_by_closures() -> None:
    rng = nums()
    g: Callable[[int], int] = lambda a: next(rng) + a
    assert g(10) == 11

    def h() -> int:
        return next(rng)

    assert h() == 2 and partial(play, rng)(5) == 15


def total(*values: object) -> float:
    acc = 0.0
    for v in values:
        if isinstance(v, (int, float)):
            acc += v
    return acc


def scale(w: int, size: float) -> float:
    return (w - 1) / (size or 1) + (size if size > 5 else 2) * 0.5


def test_mixed_numbers() -> None:
    assert total(1, 2.5, "x", True) == 4.5 and scale(9, 0.0) == 9.0 and scale(9, 2.0) == 5.0


class Team:
    n: int = 0


def test_none_among_elements() -> None:
    seen: list[str] = []
    for n, c in [("ann", "Oslo"), ("bob", None)]:
        seen.append(n + (c or "-"))
    assert seen == ["annOslo", "bob-"]
    ts = [Team(), Team()]
    a = [ts[s] if s < len(ts) else None for s in range(3)]
    b = [s if s > 0 else None for s in range(2)]
    assert len(a) == 3 and a[2] is None and a[0] is ts[0] and b == [None, 1]


class Shape:
    def accept(self) -> float:
        if isinstance(self, Circle):
            return radius(self) + held(self)
        return 0.0


class Circle(Shape):
    r: float = 1.5


def radius(c: Circle) -> float:
    return c.r


KEPT: list[Circle] = []


def held(c: Circle) -> float:
    KEPT.append(c)
    return KEPT[-1].r


def test_narrowed_self() -> None:
    assert Circle().accept() == 3.0 and Shape().accept() == 0.0


@dataclass
class Node(ABC):
    @abstractmethod
    def kind(self) -> str: ...


@dataclass(frozen=True)
class Marker:
    pass


@dataclass
class Text(Node):
    text: str

    def kind(self) -> str:
        return "text"


def test_dataclass_over_a_fieldless_base() -> None:
    n: Node = Text("a")
    assert repr(n) == "Text(text='a')" and Text("a") == Text("a") and n.kind() == "text" and Text("a") != Text("b")


def test_datetime_constants() -> None:
    assert datetime.max.year == 9999 and date.min.toordinal() == 1 and str(datetime.min) == "0001-01-01 00:00:00"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_next_of_a_generator_expression, test_next_of_a_generator_expression.__name__)
    registry.add_test_method(test_islice, test_islice.__name__)
    registry.add_test_method(test_generator_read_by_closures, test_generator_read_by_closures.__name__)
    registry.add_test_method(test_mixed_numbers, test_mixed_numbers.__name__)
    registry.add_test_method(test_none_among_elements, test_none_among_elements.__name__)
    registry.add_test_method(test_narrowed_self, test_narrowed_self.__name__)
    registry.add_test_method(test_dataclass_over_a_fieldless_base, test_dataclass_over_a_fieldless_base.__name__)
    registry.add_test_method(test_datetime_constants, test_datetime_constants.__name__)

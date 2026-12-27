# natpy-test: kind=case expect=run
# summary: isinstance() of what may be a function or was tested for two classes, comparisons of containers seen as another class, iterators next to dict views, max() and is_dataclass() of any value
# exercises: 01-type-system/runtime-type-info.md, 03-semantics/operators-dunders.md
from __future__ import annotations

from abc import ABC
from array import array
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, is_dataclass
from enum import Enum

from test_registry import ITestRegistry


class A:
    pass


class Called:
    def __call__(self) -> int:
        return 1


class Held:
    maybe: Callable[[], int] | None = None


def one() -> int:
    return 1


# Whether a value is a function is known from its type.
def is_function(a: A, a_or_none: A | None, e: ValueError, s: str, c: Called, t: tuple[int, int], r: range) -> str:
    known = [isinstance(a, Callable), isinstance(a_or_none, Callable), isinstance(e, Callable), isinstance(s, Callable),
             isinstance(t, Callable), isinstance(r, Callable)]
    return f"{any(known)} {isinstance(c, Callable)}"


def test_isinstance_of_functions() -> None:
    assert is_function(A(), None, ValueError("a"), "a", Called(), (1, 2), range(3)) == "False True"
    h = Held()
    assert isinstance(h.maybe, object)
    h.maybe = one
    assert isinstance(h.maybe, object)


class E(ABC):
    def e(self) -> str:
        return "e"


class F(ABC):
    def f(self) -> str:
        return "f"


class Every(A, E, F):
    pass


def as_e(x: E) -> str:
    return x.e()


def as_f(x: F) -> str:
    return x.f()


# A value tested for two classes is each of them where a slot asks for it.
def tested_twice[T: A](x: T, b: bool) -> str:
    if isinstance(x, E) and isinstance(x, F):
        decided: E = x if isinstance(b, bool) else x
        return as_e(x) + as_f(x) + decided.e()
    return "-"


def test_values_tested_for_two_classes() -> None:
    assert tested_twice(Every(), True) == "efe" and tested_twice(A(), True) == "-"


def number_or_flag(o: object) -> str:
    if isinstance(o, bool):
        kind = "flag"
    elif isinstance(o, int):
        kind = "number"
    else:
        return "-"
    return f"{kind} {o + 1}"


def test_an_int_or_a_bool() -> None:
    assert (number_or_flag(True), number_or_flag(2), number_or_flag("a")) == ("flag 2", "number 3", "-")


def same_items(a: Sequence[int], b: list[int], c: array[int], d: array[float]) -> str:
    return f"{a == b} {b == a} {a == c} {c == d} {d == c} {c == b} {a != c}"


# An array equals another by its items, whatever their typecodes, and nothing else.
def test_containers_seen_as_another_class() -> None:
    b = [1, 2]
    assert same_items(b, b, array("i", b), array("d", [1.0, 2.0])) == "True True False True True False True"
    assert {1: 2} != {"a"} and {1} == frozenset({1}) and {1: "a"} == {1: "a"}


class Table:
    @staticmethod
    def keys() -> Iterator[str]:
        return iter(["a"])

    @classmethod
    def items(cls) -> Iterator[str]:
        return iter(["a"])

    def values(self) -> Iterator[str]:
        return iter(["a"])


# Only a dict's `keys()` and `items()` are views: an iterator equals nothing but itself.
def test_iterators_beside_sets() -> None:
    names = {"a"}
    it = iter(["a"])
    d = {"a": 1}
    assert Table.keys() != names and names != Table.items() and Table().values() != names
    assert it != d.keys() and it == it and d.values() != {1}


class Color(Enum):
    R = 1


def is_true[T](x: T) -> str:
    return f"{x is True} {True is x}"


def is_red[T](x: T) -> bool:
    return x is Color.R


def equals_pair[T: Sequence[int]](x: T) -> bool:
    return x == (1, 2) or (1, 2) == x


def test_a_type_parameter_beside_values() -> None:
    seen: Sequence[int] = (1, 2)
    assert is_true(True) == "True True" and is_true(False) == "False False" and is_red(Color.R)
    assert equals_pair(seen) and not equals_pair([1, 2])


@dataclass
class Point:
    x: int


def test_is_dataclass_of_anything() -> None:
    p = Point(1)
    pair = (1, 2)
    assert is_dataclass(p) and is_dataclass(Point) and not is_dataclass(1) and not is_dataclass(pair) and not is_dataclass(int)
    assert not is_dataclass(ValueError("a")) and not is_dataclass(A)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_isinstance_of_functions, test_isinstance_of_functions.__name__)
    registry.add_test_method(test_values_tested_for_two_classes, test_values_tested_for_two_classes.__name__)
    registry.add_test_method(test_an_int_or_a_bool, test_an_int_or_a_bool.__name__)
    registry.add_test_method(test_containers_seen_as_another_class, test_containers_seen_as_another_class.__name__)
    registry.add_test_method(test_iterators_beside_sets, test_iterators_beside_sets.__name__)
    registry.add_test_method(test_a_type_parameter_beside_values, test_a_type_parameter_beside_values.__name__)
    registry.add_test_method(test_is_dataclass_of_anything, test_is_dataclass_of_anything.__name__)

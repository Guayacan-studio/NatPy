# natpy-test: kind=case expect=run
# summary: Definitions and annotations of a name that exists: the last function or class of a name is the one, a second annotation stores into the first one's variable, and a method or dunder of an unusual signature may be called by name
# exercises: 03-semantics/functions-and-calls.md, 01-type-system/classes-inheritance.md
from __future__ import annotations

from typing import overload

from test_registry import ITestRegistry


def twice(a: int) -> int:
    return a


@overload
def picked(a: int) -> int: ...


@overload
def picked(a: str) -> str: ...


def picked(a: object) -> object:
    return a


class Defined:
    def first(self) -> int:
        return 1


def twice(a: str, b: int = 2) -> str:
    return a * b


def picked(a: float) -> float:
    return a / 2


class Defined:
    x: int = 4

    def second(self) -> int:
        return self.x


def test_the_last_definition_counts() -> None:
    assert twice("a") == "aa"
    assert picked(3.0) == 1.5
    assert Defined().second() == 4


class Holder:
    x: int
    items: list[int]

    def __init__(self) -> None:
        self.x: int = 1
        self.items = []


def annotated_again(c: bool, n: int, xs: list[int], h: Holder) -> str:
    c: int = c
    n: int | None = 3
    n: float = 4
    xs: object = [5]
    first = None
    first: int | None = 7
    h.x: object = 8
    h.items: object = [9]
    xs[0]: object = 6
    return f"{c}{n}{xs}{first}{h.x}{h.items}"


def test_a_second_annotation() -> None:
    assert annotated_again(True, 1, [], Holder()) == "True4[6]78[9]"


class Unusual:
    def b(*rest: int) -> int:
        return 2

    def __xor__(self) -> int:
        return 3

    def __contains__(self) -> bool:
        return True

    def __mod__(self, a: int, b: int) -> int:
        return a + b

    def __iadd__(self) -> int:
        return 4


def test_unusual_signatures() -> None:
    u = Unusual()
    assert u.b() == 2
    assert u.__xor__() == 3 and u.__contains__() and u.__mod__(1, 2) == 3 and u.__iadd__() == 4


def nones(t: tuple[None, int], p: tuple[None, None]) -> int:
    a: None = None
    a, b = t
    return b if a is None else 0


def test_none_elements() -> None:
    assert nones((None, 3), (None, None)) == 3


def declares_without_using() -> int:
    x = 1

    def g() -> int:
        nonlocal x
        return 2

    return x + g()


def test_an_unused_nonlocal() -> None:
    assert declares_without_using() == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_the_last_definition_counts, test_the_last_definition_counts.__name__)
    registry.add_test_method(test_a_second_annotation, test_a_second_annotation.__name__)
    registry.add_test_method(test_unusual_signatures, test_unusual_signatures.__name__)
    registry.add_test_method(test_none_elements, test_none_elements.__name__)
    registry.add_test_method(test_an_unused_nonlocal, test_an_unused_nonlocal.__name__)

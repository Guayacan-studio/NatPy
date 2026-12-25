# natpy-test: kind=case expect=run
# summary: members, defaults and constructors looked up through diamonds, runtime exception bases and generic bases;
#   copies of dataclasses that hold themselves
# exercises: 01-type-system/classes-inheritance.md §1a, 03-semantics/functions-and-calls.md §6a, 01-type-system/dataclasses.md
from __future__ import annotations

import copy
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Protocol

from test_registry import ITestRegistry


class Root:
    def rooted(self) -> str:
        return "root"


class Left(Root):
    pass


class Right(Root):
    pass


class State:
    v: int = 3


class Diamond(Left, Right, State):
    pass


class Counting:
    def ticks(self) -> Iterator[int]:
        yield 1
        yield 2


class CountingError(ValueError, Counting):
    pass


class Ticks:
    def items(self) -> Iterator[int]:
        return iter([1])

    @staticmethod
    def shared() -> Iterator[int]:
        yield 7


class Ticking(Ticks):
    def items(self) -> Iterator[int]:
        yield 2


class TickingOn(Ticking):
    def items(self) -> Iterator[int]:
        yield 3


def twice(x: int) -> int:
    return 2 * x


class Applies:
    def run(self, f: Callable[[int], int] = twice, n: int = 4) -> int:
        return f(n)


class AppliesToo(Applies):
    def run(self, f: Callable[[int], int] = twice, n: int = 4) -> int:
        return f(n) + 1


class Named(Protocol):
    def label(self) -> str: ...


class Tag:
    label: Callable[[], str]

    def __init__(self, text: str) -> None:
        self.label = lambda: text


def label_of[T: Named](x: T) -> str:
    return x.label()


@dataclass
class Tree:
    names: set[str]
    kids: list[Tree] = field(default_factory=list)
    size: tuple[int, dict[str, int]] = field(default_factory=lambda: (1, {"a": 1}))


def test_members_through_a_diamond() -> None:
    d = Diamond()
    d.v += 1
    assert d.v == 4 and State().v == 3
    assert d.rooted() == "root"


def test_a_generator_method_beside_a_runtime_exception_base() -> None:
    assert list(CountingError("x").ticks()) == [1, 2]


def test_generator_overrides() -> None:
    xs: list[Ticks] = [Ticks(), Ticking(), TickingOn()]
    assert [i for t in xs for i in t.items()] == [1, 2, 3]
    assert list(Ticking().items()) + list(TickingOn().items()) == [2, 3]
    assert list(xs[1].shared()) == [7]


def test_a_function_is_the_same_default_in_an_override() -> None:
    xs: list[Applies] = [Applies(), AppliesToo()]
    assert [x.run() for x in xs] == [8, 9]


def test_a_callable_attribute_is_a_protocol_method() -> None:
    assert label_of(Tag("t")) == "t"


def test_deepcopy_of_a_class_that_holds_itself() -> None:
    t = Tree({"r"}, [Tree({"k"})])
    u = copy.deepcopy(t)
    u.kids[0].names.add("new")
    u.size[1]["a"] = 2
    assert t.kids[0].names == {"k"} and t.size[1]["a"] == 1
    assert u.kids[0].names == {"k", "new"} and u.names == {"r"}


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_members_through_a_diamond, test_members_through_a_diamond.__name__)
    registry.add_test_method(
        test_a_generator_method_beside_a_runtime_exception_base,
        test_a_generator_method_beside_a_runtime_exception_base.__name__,
    )
    registry.add_test_method(test_generator_overrides, test_generator_overrides.__name__)
    registry.add_test_method(
        test_a_function_is_the_same_default_in_an_override, test_a_function_is_the_same_default_in_an_override.__name__
    )
    registry.add_test_method(
        test_a_callable_attribute_is_a_protocol_method, test_a_callable_attribute_is_a_protocol_method.__name__
    )
    registry.add_test_method(
        test_deepcopy_of_a_class_that_holds_itself, test_deepcopy_of_a_class_that_holds_itself.__name__
    )

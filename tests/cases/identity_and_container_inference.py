# natpy-test: kind=case expect=run
# summary: bool identity comparisons (`x is True`), an unannotated set-operator result, `list(generator)` with no annotation, returning a generator through an `Iterable[T]` return type, `set[T](...)` with an explicit type argument, and an interface-typed dataclass field defaulting to an empty literal
# exercises: 03-semantics/operators-dunders.md, 03-semantics/control-flow.md, 05-stdlib/builtins.md

from __future__ import annotations
from dataclasses import dataclass
from test_registry import ITestRegistry
from typing import Iterable, Iterator, Sequence


class Item:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


@dataclass(frozen=True)
class Event:
    name: str
    items: Sequence[int] = ()


def positive(x: int) -> bool:
    return x > 0


def counter(n: int) -> Iterator[int]:
    i: int = 0
    while i < n:
        yield i
        i = i + 1


def first_n(n: int) -> Iterable[int]:
    return counter(n)


def test_bool_identity() -> None:
    assert positive(1) is True
    assert positive(-1) is False
    assert positive(1) is not False
    flag: bool = positive(2)
    other: bool = positive(3)
    assert flag is other


def test_unannotated_set_operator_result() -> None:
    a: set[int] = {1, 2, 3}
    b: set[int] = {2, 3, 4}
    inter = a & b
    union = a | b
    diff = a - b
    sym = a ^ b
    assert len(inter) == 2
    assert len(union) == 4
    assert len(diff) == 1
    assert len(sym) == 2
    assert 2 in inter


def test_unannotated_list_from_generator() -> None:
    xs = list(counter(4))
    assert len(xs) == 4
    assert xs[0] == 0
    assert xs[3] == 3


def test_generator_returned_as_iterable() -> None:
    total: int = 0
    for v in first_n(4):
        total = total + v
    assert total == 6


def test_set_with_explicit_type_argument() -> None:
    items: list[Item] = [Item(1), Item(2), Item(3)]
    s = set[Item](items)
    assert len(s) == 3
    ints: set[int] = set[int]([4, 4, 5])
    assert len(ints) == 2


def test_interface_typed_field_empty_default() -> None:
    e: Event = Event("a")
    assert len(e.items) == 0
    assert e.name == "a"
    e2: Event = Event("b", [1, 2])
    assert len(e2.items) == 2
    assert e2.items[1] == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_bool_identity, test_bool_identity.__name__)
    registry.add_test_method(test_unannotated_set_operator_result, test_unannotated_set_operator_result.__name__)
    registry.add_test_method(test_unannotated_list_from_generator, test_unannotated_list_from_generator.__name__)
    registry.add_test_method(test_generator_returned_as_iterable, test_generator_returned_as_iterable.__name__)
    registry.add_test_method(test_set_with_explicit_type_argument, test_set_with_explicit_type_argument.__name__)
    registry.add_test_method(test_interface_typed_field_empty_default, test_interface_typed_field_empty_default.__name__)

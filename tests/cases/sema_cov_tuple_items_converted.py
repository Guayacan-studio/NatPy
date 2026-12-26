# natpy-test: kind=case expect=run
# summary: the items of a tuple that exists, converted one by one into the slots of another tuple type: boxes, bases, views, functions, each of them possibly None
# exercises: 02-runtime-library/tuple.md, 03-semantics/generic-variance.md
from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Callable

from test_registry import ITestRegistry


class Animal:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


class Dog(Animal):
    pass


def as_objects(t: tuple[Dog, Dog | None]) -> tuple[object, object | None]:
    return t


def as_views(t: tuple[Iterable[Dog], int]) -> tuple[Iterable[Animal], int]:
    return t


def as_maybe_views(t: tuple[Iterable[Dog] | None, int]) -> tuple[Iterable[Animal] | None, int]:
    return t


def as_bases(t: tuple[Dog | None, Dog, int]) -> tuple[Animal | None, Animal | None, float]:
    return t


def as_sequence(t: tuple[list[Dog], str]) -> tuple[Sequence[Animal], object]:
    return t


def nested(t: tuple[tuple[Dog, Dog | None], int]) -> tuple[tuple[object, Animal | None], int]:
    return t


def boxed(t: tuple[int | None, Dog]) -> tuple[object | None, object]:
    return t


def as_function(t: tuple[Callable[[int], int], int]) -> tuple[Callable[[int], object], float]:
    return t


def as_maybe_function(t: tuple[Callable[[int], int] | None, int]) -> tuple[Callable[[int], object] | None, int]:
    return t


def maybe_function(f: Callable[[int], int] | None) -> str:
    g: Callable[[int], object] | None = f
    return "none" if g is None else str(g(3))


def same_numbers(a: tuple[int, list[int]], b: tuple[float, list[float]]) -> bool:
    return a == b


def test_items_become_bases_and_views() -> None:
    rex = Dog("rex")
    first, missing = as_objects((rex, None))
    assert first is rex and missing is None and as_objects((rex, rex))[1] is rex
    assert [a.name for a in as_views(([rex], 2))[0]] == ["rex"]
    assert as_maybe_views((None, 1))[0] is None
    seen = as_maybe_views(([rex], 1))[0]
    assert seen is not None and [a.name for a in seen] == ["rex"]
    nobody, same, number = as_bases((None, rex, 1))
    assert nobody is None and same is rex and number / 2 == 0.5
    animals, text = as_sequence(([rex], "a"))
    assert animals[0].name == "rex" and str(text) == "a"
    assert nested(((rex, None), 1))[0][1] is None and nested(((rex, rex), 1))[0][1] is rex
    assert boxed((None, rex))[0] is None and str(boxed((4, rex))[0]) == "4"


def test_functions_of_another_signature() -> None:
    assert str(as_function((lambda n: n + 1, 1))[0](3)) == "4"
    assert as_maybe_function((None, 1))[0] is None
    held = as_maybe_function((lambda n: n + 1, 1))[0]
    assert held is not None and str(held(3)) == "4"
    assert maybe_function(None) == "none" and maybe_function(lambda n: n * 2) == "6"
    assert same_numbers((1, [2]), (1.0, [2.0]))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_items_become_bases_and_views, test_items_become_bases_and_views.__name__)
    registry.add_test_method(test_functions_of_another_signature, test_functions_of_another_signature.__name__)

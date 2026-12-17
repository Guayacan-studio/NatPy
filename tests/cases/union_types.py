# natpy-test: kind=case expect=run
# summary: union parameters as compile-time overload sugar (unions.md) --
#   reference-class/interface/str/primitive/generic-arg arms, 3+-arm chains,
#   `| None` propagating into every arm, `typing.Union`, `SupportsIndex`
#   accepting ints and user __index__ classes, first-declaration-order match
#   between related classes (Dog | Puppy), multi-param cartesian
#   combinatorics, `f(None)` selecting the first arm, a body with no
#   narrowing at all (each expansion just uses its own copy's concrete
#   type), and a body with isinstance() folding per expansion copy
#   (guard clause, else-branch)
# exercises: unions.md, nullability.md §4, typing SupportsIndex,
#   functions-and-calls.md §11

from __future__ import annotations
from natpy import value_type
from dataclasses import dataclass
from test_registry import ITestRegistry
from typing import SupportsIndex
from typing import Union


@value_type
@dataclass(frozen=True)
class Vector2I:
    x: int = 0
    y: int = 0


@value_type
@dataclass(frozen=True)
class Vector2F:
    x: float = 0.0
    y: float = 0.0


class Cat:
    def sound(self) -> str:
        return "meow"


class Dog:
    def sound(self) -> str:
        return "woof"


class Puppy(Dog):
    def sound(self) -> str:
        return "yip"


class Idx(SupportsIndex):
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __index__(self) -> int:
        return self.n


def speak(pet: Cat | Dog) -> str:
    if isinstance(pet, Cat):
        return "cat:" + pet.sound()
    return "dog:" + pet.sound()


def describe(v: int | str | float) -> str:
    if isinstance(v, int):
        return "int " + str(v + 1)
    if isinstance(v, str):
        return "str " + v.upper()
    return "float " + str(v * 2)


def maybe_len(v: str | list[int] | None) -> int:
    if v is None:
        return -1
    if isinstance(v, str):
        return len(v)
    return sum(v)


class Mouse:
    def squeak(self) -> str:
        return "squeak"


# Each copy is `Cat | None` or `Mouse | None`: the other arm's isinstance()
# is statically false even though the parameter is nullable, so its branch
# is neither checked nor emitted in that copy.
def react(p: Cat | Mouse | None) -> str:
    if isinstance(p, Cat):
        return p.sound()
    if isinstance(p, Mouse):
        return p.squeak()
    return "none"


def via_typing_union(v: Union[int, str]) -> str:
    if isinstance(v, str):
        return v
    return str(v)


def as_index(i: int | SupportsIndex) -> int:
    if isinstance(i, int):
        return i
    return i.__index__()


def pick(key: int | SupportsIndex | str) -> str:
    if isinstance(key, str):
        return "name " + key
    elif isinstance(key, int):
        return "index " + str(key)
    return "index " + str(key.__index__())


# A body with no narrowing at all. A `Puppy` argument selects the first
# accepting expansion (`Dog`, declaration order) and still barks "yip"
# through ordinary virtual dispatch.
def only_bark(pet: Dog | Puppy) -> str:
    return pet.sound()


# Multi-param cartesian combinatorics: 2 arms x 2 arms = 4 expansions, first
# union parameter (`a`) outermost.
def combine(a: Cat | Dog, b: int | str) -> str:
    return a.sound() + ":" + str(b)


# A union of two distinct value types (Vector2I | Vector2F): each expansion's
# body reads the value back through its own copy's concrete (non-union) type
# -- no std::variant/std::get involved, just an ordinary per-expansion local.
def describe_vector(v: Vector2I | Vector2F) -> str:
    if isinstance(v, Vector2I):
        return "int"
    return "float"


def sum_components(v: Vector2I | Vector2F) -> float:
    if isinstance(v, Vector2I):
        return float(v.x + v.y)
    return v.x + v.y


def name_of(v: Cat | str) -> str:
    if not isinstance(v, Cat):
        return v
    return v.sound()


def test_reference_arms() -> None:
    assert speak(Cat()) == "cat:meow"
    assert speak(Dog()) == "dog:woof"
    assert speak(Puppy()) == "dog:yip"


def test_primitive_and_str_arms() -> None:
    assert describe(4) == "int 5"
    assert describe("ab") == "str AB"
    assert describe(1.5) == "float 3.0"
    assert via_typing_union(7) == "7"
    assert via_typing_union("x") == "x"


def test_none_arm_and_container_arm() -> None:
    assert maybe_len(None) == -1
    assert maybe_len("abc") == 3
    assert maybe_len([1, 2, 3]) == 6
    assert react(Cat()) == "meow"
    assert react(Mouse()) == "squeak"
    assert react(None) == "none"


def test_supports_index() -> None:
    # `SupportsIndex` is an ordinary interface (unions.md): a plain `int` is
    # never implicitly boxed into it, so `as_index`/`pick` above declare an
    # explicit `int` arm alongside `SupportsIndex` to accept one directly.
    assert as_index(3) == 3
    assert as_index(True) == 1
    assert as_index(Idx(9)) == 9
    assert pick(2) == "index 2"
    assert pick(Idx(4)) == "index 4"
    assert pick("k") == "name k"
    items = [10, 20, 30, 40]
    # A user `__index__` class used with every `list` item-dunder overload
    # set (functions-and-calls.md §11's `int` / `SupportsIndex` / `slice`
    # ordered arms) -- the plain `int` arm is zero-overhead; `Idx` exercises
    # the `SupportsIndex` arm specifically.
    assert items[Idx(1)] == 20
    items[Idx(1)] = 21
    assert items == [10, 21, 30, 40]
    del items[Idx(0)]
    assert items == [21, 30, 40]
    assert items.pop(Idx(1)) == 30
    items.insert(Idx(0), 5)
    assert items == [5, 21, 40]
    assert items.pop() == 40
    assert items.pop(-1) == 21
    assert items == [5]
    # Augmented subscript assignment (`x[k] op= v`) reads through
    # `__getitem__` and writes through `__setitem__` in one statement --
    # both a plain int key and a `SupportsIndex` key.
    items = [1, 2, 3]
    items[1] += 10
    assert items == [1, 12, 3]
    items[Idx(2)] += 100
    assert items == [1, 12, 103]


def test_first_match_and_combinatorics() -> None:
    assert only_bark(Dog()) == "woof"
    assert only_bark(Puppy()) == "yip"
    assert combine(Cat(), 1) == "meow:1"
    assert combine(Cat(), "x") == "meow:x"
    assert combine(Dog(), 1) == "woof:1"
    assert combine(Dog(), "x") == "woof:x"


def test_guard_clause_narrowing() -> None:
    assert name_of("tom") == "tom"
    assert name_of(Cat()) == "meow"


def test_value_type_arms() -> None:
    assert describe_vector(Vector2I(1, 2)) == "int"
    assert describe_vector(Vector2F(1.5, 2.5)) == "float"
    assert sum_components(Vector2I(3, 4)) == 7.0
    assert sum_components(Vector2F(1.5, 2.5)) == 4.0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_reference_arms, test_reference_arms.__name__)
    registry.add_test_method(test_primitive_and_str_arms, test_primitive_and_str_arms.__name__)
    registry.add_test_method(test_none_arm_and_container_arm, test_none_arm_and_container_arm.__name__)
    registry.add_test_method(test_supports_index, test_supports_index.__name__)
    registry.add_test_method(test_first_match_and_combinatorics, test_first_match_and_combinatorics.__name__)
    registry.add_test_method(test_guard_clause_narrowing, test_guard_clause_narrowing.__name__)
    registry.add_test_method(test_value_type_arms, test_value_type_arms.__name__)

# natpy-test: kind=error expect=error error-stage=resolve
# summary: a value type is stored where it is used, so one that holds itself has no finite size: in a field, a nullable
#   field, a tuple, another value type, a base, or a generic value type of itself. A list or a class of it is no part of it
# expect-error: field 'inner' makes the value type 'Direct' hold itself
# expect-error: field 'inner' makes the value type 'Nullable' hold itself
# expect-error: field 'pairs' makes the value type 'InTuple' hold itself
# expect-error: field 'other' makes the value type 'First' hold itself
# expect-error: field 'boxed' makes the value type 'InBox' hold itself
# expect-error: field 'child' makes the value type 'Parent' hold itself
from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type


@value_type
@dataclass
class Direct:
    inner: Direct


@value_type
@dataclass
class Nullable:
    a: int
    inner: Nullable | None


@value_type
@dataclass
class InTuple:
    pairs: tuple[int, tuple[InTuple, int]]


@value_type
@dataclass
class First:
    a: int
    other: Second


@value_type
@dataclass
class Second:
    first: tuple[First, int]


@value_type
@dataclass
class Box[T]:
    v: T


@value_type
@dataclass
class InBox:
    boxed: Box[tuple[InBox, int]]
    fine: Box[int]


@value_type
@dataclass
class Parent:
    child: Child


@value_type
@dataclass
class Child(Parent):
    a: int


class Node:
    v: Listed

    def __init__(self, v: Listed) -> None:
        self.v = v


@value_type
@dataclass
class Listed:
    a: Box[int]
    b: Box[str]
    more: list[Listed]
    node: Node | None


def __main__() -> int:
    return 0

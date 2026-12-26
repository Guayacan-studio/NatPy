# What the checker makes of a program around one of its errors: a value or a type argument it does not know.
from __future__ import annotations

import os
from builtins import frozenset as Frozen
from collections.abc import Callable
from dataclasses import dataclass

from natpy import value_type


@value_type
@dataclass
class Tag[T]:
    def size(self) -> int:
        return 2


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    @staticmethod
    def twice(x: T) -> str:
        return f"{x}{x}"


class Holder:
    x: int

    def __init__(self) -> None:
        self.x = 0

    def stores(self) -> None:
        for self.x in nope():  # ERR name 'nope' is not defined
            pass


def constructors_of_unknown_items() -> None:
    a: set[Nope] = set([1])  # ERR unresolved type name 'Nope'
    b: list[Nope] = list((1,))  # ERR unresolved type name 'Nope'
    c: list[Nope] = sorted([1])  # ERR unresolved type name 'Nope'
    d: frozenset[Nope] = frozenset([1])  # ERR unresolved type name 'Nope'
    e: set[os.nope] = set([])  # ERR unresolved type 'nope' in module 'os'
    f: dict[Nope, int] = {}  # ERR unresolved type name 'Nope'
    f["a"] = 1


def targets_and_items_of_unknown_values() -> None:
    items = [3]
    for items[0] in items.nope:  # ERR 'list[int]' object has no attribute 'nope'
        pass
    held = [nope(1)]  # ERR name 'nope' is not defined
    held[0].x
    sorted(Frozen(nope))  # ERR name 'nope' is not defined
    total: nope = 0  # ERR unresolved type name 'nope'
    total + 1
    first = lambda o: 0 if o is None else o
    [first(nope), first(None), first(1)]  # ERR name 'nope' is not defined


def instantiations_of_a_value_type() -> None:
    s: Tag[int] = Tag[object]()  # ERR each instantiation of the @value_type 'Tag' is a type of its own


def defaulted[T](x: T, f: Callable[[T], str] = Box[T].twice) -> str:  # ERR a default value cannot name 'T', a type parameter of 'defaulted'
    return f(x)


def __main__() -> int:
    return 0

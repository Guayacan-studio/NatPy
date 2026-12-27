# natpy-test: kind=error expect=error error-stage=check
# summary: fields read before `__init__` assigned them, or left unassigned on a path: through a property, a chain of
#   methods, a property read by a method, an augmented assignment; reported once however often they are read; a value type
#   that holds a reference is unsafe too, and so is one that inherits it
# expect-error: field 'a' of class 'ThroughMethods'
# expect-error: field 'b' of class 'ThroughMethods'
# expect-error: field 'pair' of class 'Partly' is not assigned on every path through '__init__'
# expect-error: field 'derived' of class 'Partly' is not assigned on every path through '__init__'
# expect-error: field 'x' of class 'Twice'
# expect-error: field 'v' of class 'ByLength' is not assigned on every path through '__init__'
from __future__ import annotations

from collections.abc import Sized
from dataclasses import dataclass

from natpy import value_type


class Item:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


@value_type
@dataclass(frozen=True)
class Named:
    item: Item


@value_type
@dataclass(frozen=True)
class Derived(Named):
    n: int


class ByLength:
    v: list[int]

    def __init__(self, t: Sized) -> None:
        try:
            if t:  # its own `__len__` may raise
                self.v = [1]
            else:
                self.v = [2]
        except ValueError:
            print("caught")


class ThroughMethods:
    a: Item
    b: Item

    def __init__(self) -> None:
        self.outer()
        self.a = Item(1)
        self.b = Item(2)

    def outer(self) -> int:
        return self.inner() + self.size

    def inner(self) -> int:
        return self.a.v

    @property
    def size(self) -> int:
        return self.b.v


class Partly:
    pair: Named
    derived: Derived

    def __init__(self, n: int) -> None:
        if n > 1:
            return
        if n > 0:
            return
        self.pair = Named(Item(1))
        self.derived = Derived(Item(1), 2)


class Twice:
    x: Item

    def __init__(self) -> None:
        print(self.x.v)
        print(self.x.v)
        self.x = Item(1)


def __main__() -> int:
    return 0

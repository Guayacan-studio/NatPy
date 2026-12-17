# natpy-test: kind=error expect=error error-stage=check
# summary: a @value_type method cannot assign, augment or delete a field of `self` outside `__init__`: a
#   value's methods run on it read-only (the value may be a copy of a list element or a field CPython would
#   mutate in place); a store from outside the class, or in a reference class, is unaffected. The same
#   holds for a `cython.libcpp` field used through an operation C++ offers only on a non-const object
#   (`self.items.data()`, `self.items.push_back(x)`, `self.items[0] = x`, `cython.address(self.items)`),
#   while its read-only accessors (`size()`, `self.items[0]`) stay legal
# exercises: 01-type-system/value-vs-reference.md
# expect-error: a @value_type method cannot assign 'self.at'
# expect-error: a @value_type method cannot assign 'self.steps'
# expect-error: a @value_type method cannot use 'self.items' through 'data()'
# expect-error: a @value_type method cannot use 'self.items' through 'push_back()'
# expect-error: a @value_type method cannot use 'self.items' through an item assignment
# expect-error: a @value_type method cannot use 'self.items' through 'cython.address'

from __future__ import annotations

from dataclasses import dataclass

import cython
from cython.libc.stdint import int32_t
from cython.libcpp import vector
from natpy import value_type


@dataclass
@value_type
class Cursor:
    at: tuple[int, int]
    steps: int

    def advance(self, dx: int, dy: int) -> None:
        self.at = (self.at[0] + dx, self.at[1] + dy)
        self.steps += 1


@dataclass
@value_type
class Samples:
    items: vector[int32_t]

    def first(self) -> int:
        p: cython.pointer[int32_t] = self.items.data()
        return int(p[0]) + int(self.items[0]) + int(self.items.size())

    def grow(self) -> None:
        self.items.push_back(1)
        self.items[0] = 2

    def where(self) -> cython.pointer[vector[int32_t]]:
        return cython.address(self.items)


def __main__() -> int:
    k = Cursor((0, 0), 0)
    k.at = (1, 1)
    k.advance(1, 1)
    return 0

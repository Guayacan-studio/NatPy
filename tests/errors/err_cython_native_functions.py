# natpy-test: kind=error expect=error error-stage=check
# summary: the cython native functions are checked: offsetof(T, "field") needs a concrete,
#   standard-layout @value_type (no fields split between a @value_type base and its subclass,
#   itself or in a field's type) and a string literal naming one of its fields; none of
#   them can be subscripted (`cython.sizeof[T]()`), by module or as an imported name
# exercises: 01-type-system/primitives.md
# expect-error: offsetof() requires a @value_type, not 'Node'
# expect-error: offsetof(): 'Vec2' has no field 'z'
# expect-error: offsetof() field name must be a string literal
# expect-error: offsetof() requires a standard-layout @value_type, but 'Vec3' has a tuple or a Callable for a field, or fields split between a @value_type base and a subclass, itself or in a field's type
# expect-error: offsetof() requires a standard-layout @value_type, but 'Pair' has a tuple or a Callable for a field, or fields split between a @value_type base and a subclass, itself or in a field's type
# expect-error: offsetof() requires a standard-layout @value_type, but 'Hook' has a tuple or a Callable for a field, or fields split between a @value_type base and a subclass, itself or in a field's type
# expect-error: offsetof() requires a concrete instantiation of generic 'Pair'
# expect-error: offsetof() takes exactly 2 arguments: a @value_type and a field name
# expect-error: cython.sizeof cannot be subscripted; write cython.sizeof(T)
# expect-error: cython.cast cannot be subscripted; write cython.cast(T, x)
# expect-error: cython.sizeof cannot be subscripted; write cython.sizeof(T)

from collections.abc import Callable
from dataclasses import dataclass

import cython
from cython import sizeof
from natpy import value_type


class Node:
    value: int

    def __init__(self) -> None:
        self.value = 0


@dataclass(frozen=True)
@value_type
@dataclass
class Hook:
    call: Callable[[int], int]


@value_type
class Vec2:
    x: cython.float
    y: cython.float


@dataclass(frozen=True)
@value_type
class Vec3(Vec2):
    z: cython.float


@dataclass(frozen=True)
@value_type
class Pair[T]:
    first: T
    second: T


def __main__() -> int:
    name: str = "x"
    a = cython.offsetof(Node, "value")
    cython.offsetof(Hook, "call")
    b = cython.offsetof(Vec2, "z")
    c = cython.offsetof(Vec2, name)
    d = cython.offsetof(Vec3, "z")
    e = cython.offsetof(Pair, "first")
    f = cython.offsetof(Vec2)
    g = cython.offsetof(Pair[Vec3], "second")
    h = cython.sizeof[cython.float]()
    i = cython.cast[cython.int](cython.int, 1.5)
    j = sizeof[cython.float]()
    return 0

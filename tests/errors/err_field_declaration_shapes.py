# natpy-test: kind=error expect=error
# summary: class variables and field() declarations with no meaning
# expect-error: class variable 'size' must be annotated 'ClassVar[T]' with a type T (not a bare 'ClassVar', nor 'ClassVar[Final[...]]')
# expect-error: class variable 'items' cannot mention a type parameter: one value is shared by every parametrization of the class
# expect-error: 'object.__init__()' takes no arguments -- class 'Forwarding' has no base class to forward them to
# expect-error: field() on 'Plain.x' only applies to a @dataclass field
# expect-error: default_factory of 'Factories.x' must name a class or a function, or be a lambda with no parameters
# expect-error: default_factory of 'Factories.y' must name a class or a function, or be a lambda with no parameters
# expect-error: class variable 'size' cannot be computed from a type parameter: one value is shared by every parametrization of the class
# expect-error: unsupported default value expression: the class-body value of 'Generic3.items' depends on a type parameter, but CPython evaluates it once for every parametrization of the class -- assign it in '__init__' instead
from __future__ import annotations

from dataclasses import dataclass, field
from typing import ClassVar


def count(x: int) -> int:
    return x


class Bare:
    size: ClassVar = 1


class Generic1[T]:
    items: ClassVar[list[T]] = []


class Generic2[T]:
    size: ClassVar[int] = count(T)


def fresh() -> list[int]:
    return []


class Generic3[T]:
    items: list[T] = fresh()


class Plain:
    x: int = field(default=1)


@dataclass
class Factories:
    x: list[int] = field(default_factory=fresh())
    y: list[int] = field(default_factory=lambda z: [])


class Forwarding:
    def __init__(self) -> None:
        super().__init__(1)


def __main__() -> int:
    return 0

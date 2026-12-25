# natpy-test: kind=error expect=error
# summary: what a class body declares wrongly is reported where it is declared
# expect-error: method 'none' has no parameter for the instance: declare 'self' first, or make it a @staticmethod
# expect-error: method 'star' has no parameter for the instance: declare 'self' first, or make it a @staticmethod
# expect-error: method 'cls_method' has no parameter for the class: declare 'cls' first
# expect-error: 'Iterates.__iter__' takes a parameter that 'for' and 'iter()' give no argument for
# expect-error: 'IteratesNothing.__iter__' must return an iterator: declare '-> Iterator[T]' and 'yield' the elements, or return 'iter(...)' of a container
# expect-error: 'IteratesIterable.__iter__' must return an iterator: declare '-> Iterator[T]' and 'yield' the elements, or return 'iter(...)' of a container
# expect-error: 'Twice.a' is declared twice in the class
# expect-error: 'Twice.f' is declared twice in the class
# expect-error: 'Twice.p' is declared twice in the class
# expect-error: variable 'twice' is declared twice in the module
# expect-error: 'Allocates.__new__' would never be called: CPython calls '__new__' from its dynamic class-creation, attribute-lookup or pickle machinery, which NatPy's statically resolved classes do not have
# expect-error: type parameter 'T' of method 'f' is already a type parameter of its class: rename one of them
# expect-error: property 'size' has no getter
# expect-error: class variable 'bare' must be annotated 'ClassVar[T]' with a type T (not a bare 'ClassVar', nor 'ClassVar[Final[...]]')
# expect-error: class variable 'final' must be annotated 'ClassVar[T]' with a type T (not a bare 'ClassVar', nor 'ClassVar[Final[...]]')
# expect-error: class variable 'empty' needs a value in the class body ('empty: ClassVar[T] = value'): it has no per-instance storage for '__init__' to fill
# expect-error: class variable 'computed' needs a value in the class body ('computed: ClassVar[T] = value'): it has no per-instance storage for '__init__' to fill
# expect-error: field() on 'Starting.computed' only applies to a @dataclass field
# expect-error: class variable 'called' needs a value in the class body ('called: ClassVar[T] = value'): it has no per-instance storage for '__init__' to fill
# expect-error: field() on 'Starting.called' only applies to a @dataclass field
# expect-error: class variable 'param' cannot mention a type parameter: one value is shared by every parametrization of the class
# expect-error: class variable 'params' cannot mention a type parameter: one value is shared by every parametrization of the class
# expect-error: class variable 'from_param' cannot be computed from a type parameter: one value is shared by every parametrization of the class
# expect-error: unresolved type name 'Unknown'
# expect-error: unsupported default value expression: the class-body value of 'Starting.shared' depends on a type parameter, but CPython evaluates it once for every parametrization of the class
# expect-error: cannot infer the type of bare 'Final' field 'Untyped.a' from its initializer -- annotate it 'Final[T]'
# expect-error: cannot infer the type of bare 'Final' field 'Untyped.b' from its initializer -- annotate it 'Final[T]'
# expect-error: value type 'Itself' would hold a value of its own type in place: make it a reference class, or keep that field in a list
# expect-error: value type 'Left' would hold a value of its own type in place: make it a reference class, or keep that field in a list
# expect-error: value type 'Right' would hold a value of its own type in place: make it a reference class, or keep that field in a list
# expect-error: __iadd__ cannot be declared on Frozen: it is an immutable type (fields cannot be mutated in place)
# expect-error: class 'NamesDerived' names 'type[Names1]' in a field or signature, and 'Names1' needs 'NamesDerived' to be defined first
# expect-error: class 'NamesDerived' names 'type[Names2]' in a field or signature, and 'Names2' needs 'NamesDerived' to be defined first
# expect-error: class 'Names1' names 'type[Names2]' in a field or signature, and 'Names2' needs 'Names1' to be defined first
# expect-error: class 'Names2' names 'type[Names1]' in a field or signature, and 'Names1' needs 'Names2' to be defined first
# expect-error: class 'Names2' names 'type[NamesDerived]' in a field or signature, and 'NamesDerived' needs 'Names2' to be defined first
# expect-error: 'yields_int' is a generator: declare what it returns as 'Iterator[T]', T being the type of the values it yields (control-flow.md §3)
# expect-error: 'yields_none' is a generator: declare what it returns as 'Iterator[T]', T being the type of the values it yields (control-flow.md §3)
# expect-error: 'FieldAndMethod.size' is declared twice in the class
# expect-error: bare 'Final' requires an explicit type argument here -- use 'Final[T]'
# expect-error: a bare 'Enum' is only allowed as a whole parameter annotation, where it desugars to an implicit enum-kind-bounded type parameter
# expect-error: 'yields_animal' is a generator: declare what it returns as 'Iterator[T]', T being the type of the values it yields (control-flow.md §3)
# expect-error: class variable 'extended' must be annotated 'ClassVar[T]' with a type T (not a bare 'ClassVar', nor 'ClassVar[Final[...]]')
# expect-error: unresolved module reference 'Aliases' in type expression
from __future__ import annotations

import typing
import typing_extensions
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from enum import Enum
from typing import ClassVar, Final

from natpy import value_type


class NoReceiver:
    def none() -> int:
        return 1

    def star(*args: int) -> int:
        return 1

    @classmethod
    def cls_method() -> int:
        return 1


class Iterates:
    def __iter__(self, start: int) -> Iterator[int]:
        yield start


class IteratesNothing:
    def __iter__(self) -> None:
        pass


class IteratesIterable:
    def __iter__(self) -> Iterable[int]:
        return [1]


class Twice:
    a: int = 1
    a: int = 2

    def f(self) -> int:
        return 1

    def f(self) -> int:
        return 2

    @property
    def p(self) -> int:
        return 1

    @property
    def p(self) -> int:
        return 2


twice: int = 1
twice: str = "a"


class Allocates:
    def __new__(cls) -> Allocates:
        return Allocates()


class Reused[T]:
    def f[T](self, x: T) -> T:
        return x


class SetterOnly:
    @size.setter
    def size(self, value: int) -> None:
        pass


class Starting[T]:
    bare: ClassVar = 1
    final: ClassVar[Final[int]] = 1
    empty: ClassVar[int]
    computed: ClassVar[list[int]] = field(default_factory=list)
    called: ClassVar[int] = field(default=1)
    param: ClassVar[T] = 1
    params: ClassVar[list[T]] = []
    from_param: ClassVar[object] = Reused[T]()
    fine: ClassVar[int] = 1
    unknown: ClassVar[Unknown] = 1
    shared: object = Reused[T]()


class Untyped:
    a: Final = None
    b: Final = []


@value_type
@dataclass
class Itself:
    inner: Itself | None = None


@value_type
@dataclass
class Left:
    right: Right


@value_type
@dataclass
class Right:
    pair: tuple[int, tuple[Left, int]]


@dataclass(frozen=True)
class Frozen:
    x: int

    def __iadd__(self, other: int) -> Frozen:
        return self


class Aliases:
    type Bad = Unknown


class NamesDerived:
    def f(self, one: type[Names1], two: type[Names2]) -> None:
        pass


class Names1:
    def f(self, two: type[Names2]) -> None:
        pass


class Names2:
    def f(self, one: type[Names1], base: type[NamesDerived]) -> None:
        pass


def yields_int() -> int:
    yield 1


def yields_none() -> None:
    yield 1


def constrained[T: (int, Unknown)](x: T) -> T:
    return x


def returns_unknown() -> Unknown:
    return 1


class Context:
    def __enter__(self) -> None:
        pass

    def __exit__(self, kind: Unknown, value: object, trace: object) -> None:
        pass


class FieldAndMethod:
    size: int

    @property
    def size(self) -> int:
        return 1


later: Final
kind: Enum = 1
type Broken[T] = tuple[T, Unknown]


def yields_unknown() -> Unknown:
    yield 1


def yields_animal() -> Frozen:
    yield 1


class SpelledTyping:
    bare: typing.ClassVar = 1
    extended: typing_extensions.ClassVar = 1
    other: Aliases.ClassVar = 1


def __main__() -> int:
    return 0

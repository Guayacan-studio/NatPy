# Methods, overload sets, defaults and declarations of a name: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, ClassVar, Final, overload


class C:
    kind: ClassVar[int] = 1
    x: int
    items: list[int]

    def __init__(self, x: int = 0) -> None:
        self.x = x
        self.items: list[int] = []

    def m(self, a: int = 1) -> int:
        return self.x + a

    @property
    def p(self) -> int:
        return self.x

    @staticmethod
    def s(a: int) -> int:
        return a

    @classmethod
    def make(cls) -> C:
        return C(1)


class OverloadedBase:
    @overload
    def m(self, a: int) -> int: ...

    @overload
    def m(self, a: str) -> str | None: ...

    def m(self, a: object) -> object:
        return a


class SameOverloads(OverloadedBase):
    @overload
    def m(self, a: int) -> int: ...

    @overload
    def m(self, a: str) -> str | None: ...

    def m(self, a: object) -> object:
        return a


class OtherArity(OverloadedBase):
    @overload
    def m(self, a: int, b: int) -> int: ...

    @overload
    def m(self, a: str, b: int) -> str | None: ...

    def m(self, a: object, b: int) -> object:  # ERR 'OtherArity.m' overrides 'OverloadedBase.m', and an overloaded method may only override one whose overload set is identical,
        return a


class OtherParameter(OverloadedBase):
    @overload
    def m(self, a: float) -> int: ...

    @overload
    def m(self, a: str) -> str | None: ...

    def m(self, a: object) -> object:  # ERR 'OtherParameter.m' overrides 'OverloadedBase.m', and an overloaded method may only override one whose overload set is identical,
        return a  # ERR incompatible type: 'float' is not assignable to 'int'


class NullableParameter(OverloadedBase):
    @overload
    def m(self, a: int) -> int: ...

    @overload
    def m(self, a: str | None) -> str | None: ...

    def m(self, a: object) -> object:  # ERR 'NullableParameter.m' overrides 'OverloadedBase.m', and an overloaded method may only override one whose overload set is
        return a


class NoResult(OverloadedBase):
    @overload
    def m(self, a: int) -> None: ...

    @overload
    def m(self, a: str) -> str | None: ...

    def m(self, a: object) -> object:  # ERR 'NoResult.m' overrides 'OverloadedBase.m', and an overloaded method may only override one whose overload set is identical,
        return a  # ERR incompatible type: 'int' is not assignable to 'None'


class OtherResult(OverloadedBase):
    @overload
    def m(self, a: int) -> str: ...

    @overload
    def m(self, a: str) -> str | None: ...

    def m(self, a: object) -> object:  # ERR 'OtherResult.m' overrides 'OverloadedBase.m', and an overloaded method may only override one whose overload set is identical,
        return a  # ERR incompatible type: 'int' is not assignable to 'str'


class NonNullResult(OverloadedBase):
    @overload
    def m(self, a: int) -> int: ...

    @overload
    def m(self, a: str) -> str: ...

    def m(self, a: object) -> object:  # ERR 'NonNullResult.m' overrides 'OverloadedBase.m', and an overloaded method may only override one whose overload set is identical,
        return a


class HasNone:
    a: None
    b: int

    def __init__(self) -> None:
        self.a = None
        self.b = 1

    @property
    def q(self) -> int:
        return 1


def three() -> int:
    return 3


@dataclass
class Factories:
    a: int = field(default_factory=three)
    b: C = field(default_factory=C.make)
    c: list[int] = field(default_factory=lambda: [missing])  # ERR name 'missing' is not defined


def untyped_default(a: int = missing, b: int = 2, *c: int) -> int:  # ERR name 'missing' is not defined
    return a


def walrus_default(a: list[int] = [(x := 1)]) -> int:  # ERR unsupported default value expression: an assignment expression (':=') has no scope to bind into in a default
    return 1


def lambda_default[T](a: T, b: Callable[[T], T] = lambda x: x, c: int = 1, *d: int) -> int:
    return c


depth: Final = 3


def a_final_of_its_own() -> int:
    depth: Final = "a"
    return depth  # ERR incompatible type: 'str' is not assignable to 'int'


def fills_defaults() -> int:
    return untyped_default(b=3) + lambda_default(1, c=2)  # ERR unsupported default value expression: the default of parameter 'b' depends on a type parameter and is too complex to be filled in


only_none: None = None


def takes_none(a: None) -> int:
    return 1


def none_holds_nothing_else(h: HasNone, xs: list[None]) -> None:
    global only_none
    only_none = 3  # ERR incompatible type: 'int' is not assignable to 'None'
    h.a = 3  # ERR incompatible type: 'int' is not assignable to 'None'
    x: None = None
    x = 3  # ERR incompatible type: 'int' is not assignable to 'None'
    y: None = 3  # ERR incompatible type: 'int' is not assignable to 'None'
    takes_none(3)  # ERR incompatible type: 'int' is not assignable to 'None'
    xs[0] = 3  # ERR incompatible type: 'int' is not assignable to '_NoneType'
    return 3  # ERR incompatible type: 'int' is not assignable to 'None'


def second_annotation(a: int, b: int, h: HasNone, m: dict[str, int]) -> None:
    a: int | None = 3
    b: int = 4
    c: int = 3
    c: str = "a"  # ERR incompatible type: 'str' is not assignable to 'int'
    d = None
    d: int = 3
    h.b: str = "a"  # ERR incompatible type: 'str' is not assignable to 'int'
    h.b: int = 3
    h.q: int = 3  # ERR property 'q' has no setter (add @<name>.setter)
    m["a"]: str = "a"  # ERR incompatible type: 'str' is not assignable to 'int'
    m["a"]: int = 1


def annotation_in_each_branch(c: bool) -> None:
    if c:
        y: int = 3
        print(y)
    else:
        y: str = "a"
        print(y)


def annotations_without_type(c: C) -> None:
    a: missing = 3  # ERR unresolved type name 'missing'
    b: Final = missing  # ERR name 'missing' is not defined  # ERR cannot infer the type of bare 'Final' variable 'b' from its initializer -- annotate it 'Final[T]'
    d: Final[missing] = 3  # ERR unresolved type name 'missing'
    e: Final  # ERR Final requires an initializer at its declaration
    f: Final = 3
    f: Final = 4  # ERR cannot assign to Final name 'f'
    g: Enum  # ERR a bare 'Enum' is only allowed as a whole parameter annotation, where it desugars to an implicit enum-kind-bounded type parameter
    c.items: Final = [3]
    c.x: int


def lambda_of_a_wrong_shape[T](x: T, a: Callable[[T], T] = lambda x, y: x, b: int = 1, *c: int) -> int:  # ERR this lambda takes 2 parameters
    return b


def leaves_out_a_wrong_lambda() -> None:
    lambda_of_a_wrong_shape(1, b=2)
    a = missing  # ERR name 'missing' is not defined


@overload
def chosen(a: int) -> int: ...


@overload
def chosen(a: str) -> str: ...


def chosen(a: object) -> object:
    return a


def untyped_into_declared_names() -> None:
    f: Callable[[int], int] = lambda x: x
    f, a = chosen, 1  # ERR 'chosen' is declared with @overload and cannot be used as a value (functions-and-calls.md §11) -- call it,
    f, b = lambda x: x, 1


def __main__() -> int:
    return 0

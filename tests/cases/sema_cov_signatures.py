# natpy-test: kind=case expect=run
# summary: default values, union parameters, overloads, decorator arguments and enum constants resolved from signatures
# exercises: 03-semantics/functions-and-calls.md, 01-type-system/unions.md, 01-type-system/value-vs-reference.md
from __future__ import annotations

import functools
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum, IntEnum, StrEnum, auto
from functools import wraps
from math import floor
from typing import ClassVar, Final, overload

from test_registry import ITestRegistry

type floor = int


def square(x: int) -> floor:
    return x * x


class Box:
    pass


class SubBox(Box):
    pass


class K(Enum):
    X = 1


class Inner:
    v: int = 3


class Config:
    k: ClassVar[int] = 4
    inner: ClassVar[Inner] = Inner()


COUNT: int = 5
LIMIT: Final[int] = 6


def zero() -> int:
    return 0


def by_or(x: int = zero() or 3) -> int:
    return x


def by_literals(x: bool = 1 < 2 < 3, y: bool = True and False) -> tuple[bool, bool]:
    return (x, y)


def by_call(x: bool = 1 < zero()) -> bool:
    return x


def by_chain(x: int = Config.inner.v) -> int:
    return x


def by_member(x: K = K.X) -> int:
    return x.value


def by_boxed_member(x: object = K.X) -> bool:
    return x is None


def by_final(x: int = LIMIT, y: int = -LIMIT, z: float = LIMIT * 2) -> float:
    return x + y + z


def by_variable(x: int = COUNT, y: int = Config.k, z: int = Inner().v) -> int:
    return x + y + z


def by_function(x: Callable[[], int] = zero) -> int:
    return x()


def by_branch(x: int = (3 if zero() else 4)) -> int:
    return x


def by_empty(x: tuple[int, ...] = ()) -> int:
    return len(x)


def test_defaults() -> None:
    assert by_or() == 3
    assert by_literals() == (True, False)
    assert not by_call()
    assert by_chain() == 3
    assert by_member() == 1
    assert not by_boxed_member()
    assert by_final() == 12.0
    assert by_variable() == 12
    assert by_function() == 0
    assert by_branch() == 4
    assert by_empty() == 0


class Copies[T]:
    items: list[T]
    size: int = 2
    last: T | None = None
    shared: ClassVar[int] = 3

    def __init__(self, items: list[T] = []) -> None:
        self.items = items

    def count(self, extra: dict[int, T] = {}) -> int:
        return len(self.items) + len(extra)


@dataclass
class Record[T]:
    x: T
    inner: Copies[T] = field(default_factory=lambda: Copies[T]())
    many: tuple[T, ...] = ()
    last: T | None = None


def test_generic_defaults() -> None:
    assert Copies[int]().count() == 0
    assert Copies[int]([1]).size == 2 and Copies[int]().shared == 3
    r = Record[int](1)
    assert r.x == 1 and r.many == () and r.last is None and r.inner.count() == 0


class Based:
    n: int

    def __init__(self, n: int, m: int = 3) -> None:
        self.n = n + m


class Inherits(Based):
    pass


class NoConstructor:
    pass


@dataclass
class Fields:
    a: int
    b: int = 2


class InheritsFields(Fields):
    pass


class Failure(ValueError):
    pass


def constructed(
    x: Based = Inherits(1),
    y: Based = Inherits(1, m=4),
    z: object = NoConstructor(),
    w: Fields = InheritsFields(5),
    v: Exception = Failure("q"),
) -> int:
    return x.n + y.n + w.a


class OfParameter[T]:
    def takes(self, a: object = Copies[T]()) -> bool:
        return a is None


@dataclass
class OfParameterField[T]:
    x: T
    inner: Copies[T] = Copies[T]()


unassigned: int


def test_constructed_defaults() -> None:
    assert constructed() == 14
    assert not OfParameter[int]().takes()
    assert OfParameterField[int](1).inner.count() == 0


def from_first_that_takes_it(x: str | int | float = True) -> bool:
    return isinstance(x, int)


def from_final(x: str | int = LIMIT) -> str:
    return str(x)


def from_list(x: str | list[int] = [1, 2]) -> str:
    return str(x)


def from_subclass(x: int | Box = SubBox()) -> bool:
    return isinstance(x, SubBox)


def from_not(x: str | bool = not 1) -> str:
    return str(x)


def from_inverted(x: str | int = ~4) -> str:
    return str(x)


def from_pair(x: int | tuple[int, int] = (1, 2)) -> str:
    return str(x)


def from_bytes(x: int | bytes = b"x") -> str:
    return str(x)


def from_float(x: str | float = -2.5) -> str:
    return str(x)


def from_bool(x: str | int = True) -> bool:
    return isinstance(x, int)


def from_none(x: str | int | None = None) -> str:
    return str(x)


def from_empty_dict(x: list[int] | dict[str, int] = {}) -> int:
    return len(x)


def from_empty_list(x: str | list[int] = []) -> int:
    return len(x)


class Joins:
    def join(self, x: int | str = "a" + "b", y: int | str = 3) -> str:
        return str(x) + str(y)


def test_union_defaults_choose_their_own_arm() -> None:
    assert from_final() == "6"
    assert from_list() == "[1, 2]"
    assert from_subclass()
    assert from_not() == "False" and from_inverted() == "-5"
    assert from_pair() == "(1, 2)"
    assert from_bytes() == "b'x'" and from_float() == "-2.5"
    assert from_bool()
    assert from_first_that_takes_it()
    assert from_none() == "None"
    assert from_empty_dict() == 0 and from_empty_list() == 0
    j = Joins()
    assert j.join() == "ab3" and j.join(1) == "13" and j.join(1, "z") == "1z"


class Counts:
    @overload
    def __count(self, a: int) -> int: ...
    @overload
    def __count(self, a: str) -> int: ...
    def __count(self, a: int | str) -> int:
        return 1

    def total(self) -> int:
        return self.__count(1) + self.__count("a")


@overload
def maybe(a: int) -> int: ...
@overload
def maybe(a: int | None) -> int: ...
def maybe(a: int | None) -> int:
    return 0 if a is None else a


@overload
def scaled(a: int, b: float = 1 + 1) -> float: ...
@overload
def scaled(a: str, b: float = 1 + 1) -> float: ...
def scaled(a: int | str, b: float = 1 + 1) -> float:
    return b


@overload
def two_types(a: int, b: float = 1 + 1) -> str: ...
@overload
def two_types(a: str, b: int = 1 + 1) -> str: ...
def two_types(a: int | str, b: float = 1 + 1) -> str:
    return str(b)


def test_overloads() -> None:
    assert two_types("a") == "2" and two_types("a", 3) == "3"
    assert Counts().total() == 2
    assert maybe(3) == 3 and maybe(None) == 0
    assert scaled(1) == 2.0 and scaled("a", 0.5) == 0.5


def count_all(*values: int | str) -> int:
    return len(values)


def count_named(**values: int | str | None) -> int:
    return len(values)


def test_collected_arguments() -> None:
    assert count_all(1, "a") == 2
    assert count_named(x=1, y=None, z="a") == 3
    assert square(3) == 9


def traced[**P, R](
    func: Callable[P, R] | None = None,
    *,
    text: str = "x",
    absent: str | None = None,
    on: bool = True,
    off: bool = False,
    real: float = 1.5,
    minus: int = -2,
) -> Callable[P, R]:
    def decorate(func: Callable[P, R]) -> Callable[P, R]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            TRACE.append(f"{text} {absent} {on} {off} {real} {minus}")
            return func(*args, **kwargs)

        return wrapper

    if func is not None:
        return decorate(func)
    return decorate


TRACE: list[str] = []


@traced(text="a", minus=-4)
def identity(a: int) -> int:
    return a


@functools.lru_cache
def cached(a: int) -> int:
    TRACE.append("cached")
    return a + 1


def test_decorator_arguments() -> None:
    TRACE.clear()
    assert identity(7) == 7
    assert cached(1) == 2 and cached(1) == 2
    assert TRACE == ["a None True False 1.5 -4", "cached"]


class Computed(IntEnum):
    A = 1
    B = 2
    BOTH = A | B
    ZERO = A & B
    MINUS = A - 5
    EIGHT = 10 - B
    FLOORED = (0 - 9) // 2
    MODULO = (0 - 7) % 17
    SEVEN = 14 // 2
    FAR = (0 - 9) >> 70
    ADDED = 5 + (0 - 11)
    XOR = 9 ^ 2
    INVERTED = ~B
    SHIFTED = 1 << 4
    PRODUCT = 3 * 7
    PLUS = +22
    LESS_NOTHING = 23 - 0
    LESS_NEGATIVE = 23 - (0 - 1)


class Shifts(IntEnum):
    GONE = 1 >> 70
    MOST = 1 << 62


class Highest(IntEnum):
    FIVE = 5
    TWO = 2
    NEXT = auto()


class Negative(IntEnum):
    LOW = -7
    NEXT = auto()


class Lowered(StrEnum):
    LoUd = auto()
    QUIET = "q"


def test_enum_constants() -> None:
    assert [int(v) for v in Computed] == [1, 2, 3, 0, -4, 8, -5, 10, 7, -1, -6, 11, -3, 16, 21, 22, 23, 24]
    assert int(Shifts.GONE) == 0 and int(Shifts.MOST) == 4611686018427387904
    assert int(Highest.NEXT) == 6 and int(Negative.NEXT) == -6
    assert Lowered.LoUd == "loud" and Lowered.QUIET == "q"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_defaults, test_defaults.__name__)
    registry.add_test_method(test_generic_defaults, test_generic_defaults.__name__)
    registry.add_test_method(test_constructed_defaults, test_constructed_defaults.__name__)
    registry.add_test_method(test_union_defaults_choose_their_own_arm, test_union_defaults_choose_their_own_arm.__name__)
    registry.add_test_method(test_overloads, test_overloads.__name__)
    registry.add_test_method(test_collected_arguments, test_collected_arguments.__name__)
    registry.add_test_method(test_decorator_arguments, test_decorator_arguments.__name__)
    registry.add_test_method(test_enum_constants, test_enum_constants.__name__)

# What the arguments of a call bind its type parameters to: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator
from cython.libc.stdint import uint8_t
from enum import Enum, IntEnum
from typing import Callable, ClassVar, Protocol, cast, overload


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


class D(C):
    def m(self, a: int = 1) -> int:
        return a


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def get(self) -> T:
        return self.v


class Shape(ABC):
    @abstractmethod
    def area(self) -> float: ...


class HasM(Protocol):
    def m(self, a: int = 1) -> int: ...


class Err(Exception):
    pass


class Tagged[T, U]:
    v: U

    def __init__(self, v: U) -> None:
        self.v = v


class Source[T](ABC):
    @abstractmethod
    def get(self) -> T: ...


class Sink[T](ABC):
    @abstractmethod
    def put(self, v: T) -> None: ...


class _Iterable[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


class OfOwn(_Iterable[int]):
    pass


class Deep1(Box[int]):
    pass


class Deep2(Deep1):
    pass


class Deep3(Deep2):
    pass


class Deep4(Deep3):
    pass


class Deep5(Deep4):
    pass


class Deep6(Deep5):
    pass


class Deep7(Deep6):
    pass


class Deep8(Deep7):
    pass


class Deep9(Deep8):
    pass


class Deep10(Deep9):
    pass


def fn(a: int, b: str = "x") -> int:
    return a


def none_fn(a: int) -> None:
    pass


def ident[T](a: T) -> T:
    return a


def gen(n: int) -> Iterator[int]:
    yield n


@overload
def several(a: int) -> int: ...


@overload
def several(a: str) -> str: ...


def several(a: object) -> object:
    return a


@overload
def quiet(a: int) -> None: ...


@overload
def quiet(a: uint8_t) -> uint8_t: ...


def quiet(a: object) -> object:
    raise Err()


def takes_own(a: _Iterable[int]) -> int:
    return a.v


def items_through[T, U](f: Callable[[Iterable[T]], U], a: T) -> U:
    raise Err()


@overload
def narrowed(a: int) -> uint8_t: ...


@overload
def narrowed(a: str) -> str: ...


def narrowed(a: object) -> object:
    raise Err()


def nothing() -> int:
    return 1


def one[T](a: T) -> T:
    return a


def same[T](a: T, b: T) -> T:
    return a


def items[T](a: Iterable[T]) -> T:
    return next(iter(a))


def boxed[T](a: Box[T]) -> T:
    return a.v


def tags[T, U](a: Tagged[T, U], b: Tagged[T, U]) -> T:
    raise Err()


def applied[T, U](f: Callable[[T, T], U], a: T) -> U:
    return f(a, a)


def mapped[T, U](f: Callable[[T], U], a: list[T]) -> list[U]:
    return [f(x) for x in a]


def into[T](a: Sink[T], b: Source[T]) -> T:
    return b.get()


def pinned_into[T](a: Sink[T], b: list[T]) -> T:
    return b[0]


def of_errors[T: KeyError](a: list[T]) -> T:
    return a[0]


def of_boxes[U, T: Box[U]](a: list[T], b: U) -> T:
    return missing  # ERR name 'missing' is not defined


def of_exceptions[T: Err](a: list[T]) -> T:
    return a[0]


def of_protocols[T: HasM](a: list[T]) -> T:
    return a[0]


def of_shapes[T: Shape](a: list[T]) -> T:
    return a[0]


def of_enums[T: Enum](a: list[T]) -> T:
    return a[0]


def of_numbers[T: (int, float)](a: list[T]) -> T:
    return a[0]


def of_texts[T: (str, bytes)](*a: T) -> T:
    return a[0]


def all_of[T](*a: T) -> list[T]:
    return list(a)


def functions_as_arguments(xs: list[int]) -> None:
    a: str = one(fn)  # ERR incompatible type: 'Callable[[int, str], int]' is not assignable to 'str'
    b = one(several)  # ERR 'several' is declared with @overload and cannot be used as a value (functions-and-calls.md §11) -- call it, annotate the target
    c = one(gen)
    d = one(ident)
    e = applied(nothing, 1)  # ERR cannot convert 'Callable[[], int]' to 'Callable[[int, int], int]': 'nothing' takes 0 parameters, the slot passes 2
    f = applied(fn, 1)  # ERR cannot convert 'Callable[[int, str], int]' to 'Callable[[int, int], int]': parameter 2: value type 'int' cannot be narrowed to
    g: int = mapped(several, xs)  # ERR no signature of 'several' matches Callable[[...], U]; available: (int) -> int, (str) -> str  # ERR type parameter 'T' has conflicting inferred types 'object' and 'int'  # ERR cannot convert 'list[int]' to 'list[object]': type parameter 'T' of 'list' is invariant: 'int' does not exactly match 'object'  # ERR type parameter 'T' has conflicting inferred types 'object' and 'int'  # ERR incompatible type: 'list[object]' is not assignable to 'int'
    h: int = mapped(quiet, xs)  # ERR incompatible type: 'list[_NoneType]' is not assignable to 'int'
    i: int = mapped(ident, xs)  # ERR incompatible type: 'list[int]' is not assignable to 'int'
    j: int = mapped(math.sqrt, [1.5])  # ERR incompatible type: 'list[float]' is not assignable to 'int'


def containers_as_arguments(own: _Iterable[int], sub: OfOwn, deep: Deep10, r: range, t: tuple[int, str]) -> None:
    a: str = items(own)  # ERR incompatible type: '_Iterable[int]' is not assignable to '_Iterable[T]'
    b: str = boxed(deep)  # ERR incompatible type: 'int' is not assignable to 'str'
    i: str = items(sub)  # ERR incompatible type: 'OfOwn' is not assignable to '_Iterable[T]'
    j: str = items_through(takes_own, 1)  # ERR cannot convert 'Callable[[_Iterable[int]], int]' to 'Callable[[_Iterable[int]], int]': parameter 1: '_Iterable[int]' has no  # ERR incompatible type: 'int' is not assignable to 'str'
    k: str = mapped(narrowed, [1])  # ERR type parameter 'T' has conflicting inferred types 'int' and 'str'  # ERR type parameter 'T' has conflicting inferred types 'int' and 'str'  # ERR incompatible type: 'list[str]' is not assignable to 'str'
    c: str = items(r)  # ERR incompatible type: 'int' is not assignable to 'str'
    d: int = items(t)  # ERR incompatible type: 'object' is not assignable to 'int'
    e: str = items(gen(1))  # ERR incompatible type: 'int' is not assignable to 'str'
    f: str = items(i for i in [1])  # ERR incompatible type: 'int' is not assignable to 'str'
    g: str = items([])  # ERR incompatible type: 'object' is not assignable to 'str'
    h: str = items(())  # ERR incompatible type: 'object' is not assignable to 'str'


def bare(f: Callable, a: list[int]) -> None:
    b: int = mapped(f, a)  # ERR incompatible type: 'Callable' is not assignable to 'Callable[[int], U]'  # ERR incompatible type: 'list[object]' is not assignable to 'int'
    c: int = one(f)  # ERR incompatible type: 'Callable' is not assignable to 'int'
    d: int = quieted(f, 1)


def quieted[T](f: Callable, a: T) -> T:
    return a


def noisy[T](f: Callable[[int], T | None], a: T) -> T:
    return a


def either[T: Box[int]](a: T | None, b: T | None) -> None:
    pass


def level_of[T: IntEnum](a: Callable[[T], T | None]) -> T:
    raise Err()


def level_in[T: IntEnum](a: tuple[T, ...]) -> T:
    return a[0]


def level_at[T: IntEnum, U](a: tuple[T, U]) -> list[T]:
    return [a[0]]


def level_from[T: IntEnum](a: Callable[[], T], b: T) -> list[T]:
    return [b]


def text_or_number[T: (int, str)](a: T, b: list[T] = []) -> None:
    pass


def number_after[T: (int, float)](a: list[T], b: T) -> None:
    pass


def arguments_that_do_not_fit(f: Callable[[D], D], g: Callable[[], int | None], m: dict[str, C], k: Sink[D], c: bool) -> None:
    either(C.s, f)  # ERR type parameter 'T' has conflicting inferred types 'Callable[[int], int]' and 'Callable[[D], D]'  # ERR cannot convert 'Callable[[D], D]' to 'Callable[[int], int] | None': its result: 'D' does not convert to 'int'  # ERR type parameter 'T' has conflicting inferred types 'Callable[[int], int]' and 'Callable[[D], D]'  # ERR type argument 'Callable[[int], int]' does not satisfy the bound 'Box' of type parameter 'T' of 'either'
    either(C().m, (1, None))  # ERR type argument 'object' does not satisfy the bound 'Box' of type parameter 'T' of 'either'
    either(None, None)  # ERR type argument '_NoneType' does not satisfy the bound 'Box' of type parameter 'T' of 'either'
    a = level_of(g)
    b = level_in(())  # ERR argument of type 'object' cannot bind 'level_in', declared 'IntEnum': only a class declared 'class X(IntEnum)' is accepted here
    d = level_in(gen(1))  # ERR incompatible type: a generator of 'int' is not assignable to '_VarTuple[T]' (a generator is only an Iterable)
    e = level_at(())  # ERR incompatible type: 'tuple' is not assignable to 'tuple[object, object]'
    h = level_from((1, 2), m)  # ERR incompatible type: 'tuple[int, int]' is not assignable to 'Callable[[], object]'  # ERR argument of type 'dict' cannot bind parameter 'b' of 'level_from', declared 'IntEnum': only a class declared 'class X(IntEnum)'
    text_or_number([lambda x: x])  # ERR type argument 'list' is not a member of the constraint set of type parameter 'T' of 'text_or_number' -- must be one of (int, str)
    text_or_number(cast(object, 1))  # ERR type argument 'object' is not a member of the constraint set of type parameter 'T' of 'text_or_number' -- must be one of (int,
    number_after(k, c or 2.5)  # ERR incompatible type: 'Sink[D]' is not assignable to 'list[float]'


def results_of_none() -> None:
    a: int = mapped(none_fn, [1])  # ERR incompatible type: 'list[_NoneType]' is not assignable to 'int'
    b: int = noisy(none_fn, "a")  # ERR incompatible type: 'str' is not assignable to 'int'


def bounds_that_conflict(k: Sink[C], l: Sink[D], s: Source[C], t: Source[D], c: list[C], d: list[D]) -> None:
    a: int = into(k, t)  # ERR incompatible type: 'C' is not assignable to 'int'
    b: int = into(l, s)  # ERR type parameter 'T' has conflicting inferred types 'C' and 'D'  # ERR type parameter 'T' has conflicting inferred types 'C' and 'D'
    e: int = pinned_into(l, c)  # ERR type parameter 'T' has conflicting inferred types 'C' and 'D'  # ERR type parameter 'T' has conflicting inferred types 'C' and 'D'
    f: int = pinned_into(k, d)  # ERR incompatible type: 'D' is not assignable to 'int'
    g: int = into(l, t)  # ERR incompatible type: 'D' is not assignable to 'int'


def unobserved_parameters(a: Tagged[int, str], b: Tagged[str, str], c: Tagged[int, int]) -> None:
    d: bytes = tags(a, b)  # ERR cannot convert 'Tagged[str, str]' to 'Tagged[int, str]': 'Tagged' cannot get a variance view: 'Tagged' (itself) declares an  # ERR incompatible type: 'int' is not assignable to 'bytes'
    e: bytes = tags(a, c)  # ERR type parameter 'U' has conflicting inferred types 'str' and 'int'  # ERR cannot convert 'Tagged[int, int]' to 'Tagged[int, str]': type parameter 'U' of 'Tagged' is invariant: 'int' does not exactly  # ERR type parameter 'U' has conflicting inferred types 'str' and 'int'  # ERR incompatible type: 'int' is not assignable to 'bytes'


def empty_displays_as_arguments() -> None:
    a: int = of_errors([])  # ERR incompatible type: 'KeyError' is not assignable to 'int'
    b: int = of_boxes([], 1)  # ERR incompatible type: 'Box[object]' is not assignable to 'int'
    c: int = of_shapes([])  # ERR incompatible type: 'Shape' is not assignable to 'int'
    d: int = of_enums([])  # ERR argument of type 'object' cannot bind 'of_enums', declared 'Enum': only a class declared 'class X(Enum)' is accepted here  # ERR incompatible type: 'object' is not assignable to 'int'
    k: int = of_exceptions([])  # ERR incompatible type: 'Err' is not assignable to 'int'
    l: int = of_protocols([])  # ERR type argument 'object' does not satisfy the bound 'HasM' of type parameter 'T' of 'of_protocols': it has no 'm'  # ERR incompatible type: 'object' is not assignable to 'int'
    e: str = of_numbers([])  # ERR incompatible type: 'int' is not assignable to 'str'
    f: str = of_numbers([1, 2.5])  # ERR incompatible type: 'float' is not assignable to 'str'
    g: str = of_numbers([1, "a"])  # ERR type argument 'object' is not a member of the constraint set of type parameter 'T' of 'of_numbers' -- must be one of (int, float)  # ERR incompatible type: 'object' is not assignable to 'str'
    h: int = same([], [1])  # ERR incompatible type: 'list[int]' is not assignable to 'int'
    i: int = same(None, 1)  # ERR cannot assign None to a value of type 'object': its type is not nullable here (write 'object | None' on the target to allow None)  # ERR incompatible type: 'object' is not assignable to 'int'
    j: int = same({}, None)  # ERR incompatible type: 'dict' is not assignable to '_NoneType'  # ERR incompatible type: '_NoneType' is not assignable to 'int'


def variadic_arguments(xs: list[int], t: tuple[int, str]) -> None:
    a: int = all_of(1, 2)  # ERR incompatible type: 'list[int]' is not assignable to 'int'
    b: int = all_of(*xs, "a")  # ERR incompatible type: 'list[object]' is not assignable to 'int'
    c: int = all_of(*t)  # ERR incompatible type: 'list[object]' is not assignable to 'int'
    d: int = all_of([], [1])  # ERR incompatible type: 'list[list[int]]' is not assignable to 'int'
    e: int = all_of(missing, 1)  # ERR name 'missing' is not defined  # ERR incompatible type: 'list[int]' is not assignable to 'int'
    f: int = of_texts("a", b"b")  # ERR type argument '_Sequence' is not a member of the constraint set of type parameter 'T' of 'of_texts' -- must be one of (str, bytes)  # ERR incompatible type: '_Sequence[object]' is not assignable to 'int'
    g: int = all_of()  # ERR incompatible type: 'list[T]' is not assignable to 'int'


def made(f: Callable[[int], int]) -> Iterator[int]:
    yield f(1)


def first_of[T](xs: Iterable[T]) -> T:
    return next(iter(xs))


def one_value[T](x: T) -> int:
    return 1


def named_class[T](t: type[T]) -> int:
    return 1


def generators_and_builtin_classes(c: bool) -> None:
    a: str = first_of(made(lambda x: x) if c else gen(1))  # ERR incompatible type: 'int' is not assignable to 'str'
    named_class(object)
    one_value(made(lambda x: x) if c else gen(1))
    named_class(KeyError)


def __main__() -> int:
    return 0

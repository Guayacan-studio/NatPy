# Methods, builtins, classes and generic functions as the values of `Callable` slots: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Mapping
from typing import Callable, overload


class C:
    x: int

    def __init__(self, x: int = 0) -> None:
        self.x = x

    def m(self, a: int = 1) -> int:
        return a

    @staticmethod
    def s(a: int) -> int:
        return a

    @classmethod
    def make(cls) -> C:
        return C(1)


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def get(self) -> T:
        return self.v

    @classmethod
    def make(cls, v: T) -> Box[T]:
        return cls(v)

    @staticmethod
    def zero() -> int:
        return 0

    def conv[U](self, u: U) -> U:
        return u


def dbl(a: int) -> int:
    return a * 2


class Mapper:
    def get(self, k: str, d: int = 0) -> int:
        return d


def order_keys(words: list[str], kv: Mapping[str, int], d: dict[str, int], od: OrderedDict[str, int], m: Mapper) -> None:
    a = sorted(words, key=kv.get)
    b = sorted(words, key=d.get)
    c = sorted(words, key=od.get)
    e = sorted(words, key=m.get)
    y: Callable[[str], int] = m.get


def local_shadows(Box: int, len: Callable[[str], int], list: Callable[[], int]) -> None:
    b: Callable[[str], int] = len
    c: Callable[[], int] = list


def make_err(f: Callable[[str], ValueError]) -> None:
    pass


def runtime_exception() -> None:
    make_err(ValueError)


def nested(d: dict[str, int]) -> None:
    b: Callable[[str], int] = "abc".find
    c: Callable[[int], int] = [1, 2].index
    h: Callable[[int], int | None] = {1: 2}.get
    i: Callable[[], int] = {1}.pop


def apply_to[A, B2](f: Callable[[A], B2], a: A) -> B2:
    return f(a)


def variadic(*a: int) -> int:
    return 1


def fill[U](f: Callable[[int], U], b: Box[U]) -> None:
    pass


@overload
def nothing_for(a: int) -> None: ...
@overload
def nothing_for(a: str) -> None: ...
def nothing_for(a: object) -> None:
    pass


@overload
def two_alike(a: int, b: int) -> int: ...
@overload
def two_alike(a: str, b: str) -> int: ...
def two_alike(a: object, b: object) -> int:
    return 1


def results() -> None:
    a = apply_to(lambda q: variadic, 1)
    b = apply_to(lambda q: twice, 1)
    fill(nothing_for, Box(None))
    d: Callable[[int], int | None] = nothing_for
    e: Callable[[int, int], int] = two_alike


def twice(x: int) -> int:
    return x * 2


def joined_results(b: bool, co: Callable[[], object], cc: Callable[[], C], cn: Callable[[], None], cx: Callable[[], object | None]) -> None:
    x = co if b else cc
    y = cc if b else co
    z = cn if b else cx
    w = cc if b else cn


class Heap2[T]:
    f: Callable[[T], int]

    def __init__(self, f: Callable[[T], int]) -> None:
        self.f = f


class SubHeap[T](Heap2[int]):
    def __init__(self, t: T) -> None:
        super().__init__(lambda q: q)


class SameHeap[T](Heap2[T]):
    pass


def slots() -> None:
    a: Heap2[int] = Heap2(lambda q: q)
    b: Heap2[int] = SameHeap(lambda q: q)
    c: Heap2[int] = SubHeap("a")


def converted[T, U](f: Callable[[T], U], a: T) -> dict[T, U]:
    return {}


def run_only[T](f: Callable[[T], int], a: T) -> None:
    pass


def convs() -> None:
    a: dict[int, int] = converted(lambda q: q, 1)
    e: tuple[Callable[[int], int], Callable[[int], int]] = (*(dbl,), lambda q: q)


def of_type_param[T: Mapper](t: T) -> None:
    x: Callable[[str], int] = t.get  # ERR cannot convert 'Callable[[str, int], int]' to 'Callable[[str], int]': it takes 2 parameters, the slot passes 1 (wrap it in a lambda to pass fewer)


def order_keys_rejected(words: list[str], kv: Mapping[str, int], d: dict[str, int], od: OrderedDict[str, int], m: Mapper) -> None:
    a = sorted(words, key=kv.get)
    z: Callable[[], int] = m.get  # ERR cannot convert 'Callable[[str, int], int]' to 'Callable[[], int]': it takes 2 parameters, the slot passes 0 (wrap it in a lambda to pass fewer)


def local_shadows_rejected(Box: int, len: Callable[[str], int], list: Callable[[], int]) -> None:
    a: Callable[[int], int] = Box  # ERR incompatible type: 'int' is not assignable to 'Callable[[int], int]'


def nested_rejected(d: dict[str, int]) -> None:
    a: Callable[[str], int | None] = {**d}.get  # ERR cannot convert 'Callable[[str, int | None], int | None]' to 'Callable[[str], int | None]': it takes 2 parameters, the slot passes 1 (wrap it in a lambda to pass fewer)
    e: Callable[[int], int] = [len("a")].index  # ERR cannot convert 'Callable[[U, int, int | None], int]' to 'Callable[[int], int]': it takes 3 parameters, the slot passes 1 (wrap it in a lambda to pass fewer)


def results_rejected() -> None:
    c: Callable[[int, str], int] = two_alike  # ERR no signature of 'two_alike' matches Callable[[...], int]; available: (int, int) -> int, (str, str) -> int
    f: Callable[[int], int] = two_alike  # ERR no signature of 'two_alike' matches Callable[[...], int]; available: (int, int) -> int, (str, str) -> int


def lambda_parameters() -> None:
    a = lambda *q: 1  # ERR a lambda cannot collect '*args' or '**kwargs' (control-flow.md §2a) -- use a module-level function
    b = lambda *, k=1: k  # ERR unsupported default value expression: a lambda parameter cannot have a default value -- use a nested 'def' instead  # ERR a lambda cannot read a keyword-only parameter: a call through a value passes positional arguments only (control-flow.md §2a) -- use a nested 'def' instead
    c = lambda *, k: k  # ERR a lambda cannot read a keyword-only parameter: a call through a value passes positional arguments only (control-flow.md §2a) -- use a nested 'def' instead
    d = lambda **q: 1  # ERR a lambda cannot collect '*args' or '**kwargs' (control-flow.md §2a) -- use a module-level function
    e = lambda q=1: q  # ERR unsupported default value expression: a lambda parameter cannot have a default value -- use a nested 'def' instead


def slots_rejected() -> None:
    a: Heap2[int] = Heap2(lambda q: q)
    d: Heap2[str] = SubHeap("a")  # ERR cannot convert 'SubHeap[str]' to 'Heap2[str]': type parameter 'T' of 'Heap2' is invariant: 'int' does not exactly match 'str'
    e: Box[int] = Heap2(lambda q: q)  # ERR cannot infer the type of the lambda parameter 'q': no other argument of '__init__' says what 'T' is -- annotate the variable the result goes into, or pass a 'def'  # ERR incompatible type: 'Heap2' is not assignable to 'Box[int]'


def convs_rejected() -> None:
    a: dict[int, int] = converted(lambda q: q, 1)
    b: list[int] = converted(lambda q: q, 1)  # ERR incompatible type: 'dict[int, int]' is not assignable to 'list[int]'
    c: dict[str, int] = converted(lambda q: 1, 1)  # ERR cannot convert 'dict[int, int]' to 'dict[str, int]': type parameter 'K' of 'dict' is invariant: 'int' does not exactly match 'str'
    d: list[int] = run_only(lambda q: q, 1)  # ERR cannot assign None to a value of type 'list[int]': its type is not nullable here (write 'list[int] | None' on the target to allow None)


def __main__() -> int:
    return 0

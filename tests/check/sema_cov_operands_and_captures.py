# Operands that are functions or may be None, stores into an attribute a function has not, and names rebound after a closure
# captured them, by whatever kind of target.
from __future__ import annotations

from array import array
from collections.abc import Callable
from enum import StrEnum


class N:
    def __add__(self, o: N) -> N:
        return self

    def __iadd__(self, o: N) -> N:
        return self

    def __radd__(self, o: int) -> N:
        return self


class Plain:
    def __add__(self, o: Plain) -> Plain:
        return self


class Mode(StrEnum):
    A = "a"


def fd() -> None:
    pass


def attributes_of_a_function() -> None:
    fd.v += 1  # ERR 'function' object has no attribute 'v'
    fd.v = 1  # ERR 'function' object has no attribute 'v'
    fd.v.w += 1  # ERR 'function' object has no attribute 'v'


def functions_that_hold_nothing(g: Callable[[], None]) -> None:
    print(len(fd))  # ERR len() argument must be a builtin container
    print(len(g))  # ERR len() argument must be a builtin container
    print("a" in fd)  # ERR 'in' requires a builtin container
    print("a" not in g)  # ERR 'in' requires a builtin container


def an_index_of_none(k: int | None, s: slice | None, xs: list[int], t: str, b: bytearray, a: array[int], v: tuple[int, ...]) -> None:
    print(xs[k])  # ERR cannot index with a possibly-None value of type 'int | None'
    print(t[k])  # ERR cannot index with a possibly-None value of type 'int | None'
    print(v[k])  # ERR cannot index with a possibly-None value of type 'int | None'
    print(xs[s])  # ERR cannot index with a possibly-None value of type 'slice | None'
    b[k] = 1  # ERR cannot index with a possibly-None value of type 'int | None'
    a[k] = 1  # ERR cannot index with a possibly-None value of type 'int | None'
    xs[k] += 1  # ERR cannot index with a possibly-None value of type 'int | None'
    del xs[k]  # ERR cannot index with a possibly-None value of type 'int | None'
    print(xs[k:], xs[:k])
    if k is not None:
        print(xs[k], t[k])


def an_operand_of_none(n: N, nn: N | None, k: int | None, p: Plain, q: Plain | None, xs: list[int], ys: list[int] | None) -> None:
    n + nn  # ERR value may be None: 'N | None' assigned to a non-nullable target of type 'N'
    n += nn  # ERR value may be None: 'N | None' assigned to a non-nullable target of type 'N'
    p += q  # ERR value may be None: 'Plain | None' assigned to a non-nullable target of type 'Plain'
    k + n  # ERR cannot apply operator '+' to a possibly-None value of type 'int | None'
    xs += ys  # ERR cannot apply operator '+' to a possibly-None value of type 'list[int] | None'


# A member of a StrEnum is a str, whose items are strs.
def a_member_as_items(ns: list[N]) -> None:
    ns += Mode.A  # ERR cannot convert 'str' to '_Iterable[N]'


def rebound_by_an_unpacking(a: int, b: int, c: int) -> int:
    f = lambda: a
    a, b, c = c, a, b  # ERR 'a' is reassigned after a closure already captured it
    return f()


def rebound_by_a_nested_target(a: int) -> int:
    def f() -> int:
        return a
    (b, [c, a]) = (1, (2, 3))  # ERR 'a' is reassigned after a closure already captured it
    return f() + b + c


def rebound_by_a_starred_target(a: list[int]) -> list[int]:
    f = lambda: a
    b, *a = [1, 2]  # ERR 'a' is reassigned after a closure already captured it
    return f() + [b]


def rebound_by_a_loop(a: int) -> int:
    f = lambda: a
    for b, (a, c) in [(1, (2, 3))]:  # ERR 'a' is reassigned after a closure already captured it
        print(b, c)
    return f()


def rebound_by_walruses(a: int, b: int, c: int) -> int:
    f = lambda: a + b + c
    if (a := 3) > 2:  # ERR 'a' is reassigned after a closure already captured it
        pass
    print(b := 4)  # ERR 'b' is reassigned after a closure already captured it
    while (c := c + 1) < 3:  # ERR 'c' is reassigned after a closure already captured it
        pass
    return f()


def rebound_by_a_handler(e: Exception) -> Exception:
    f = lambda: e
    try:  # ERR 'e' is reassigned after a closure already captured it
        pass
    except ValueError as e:
        pass
    return f()


# Neither the parameters of another closure nor a comprehension's own target are the captured name.
def not_rebound(a: int) -> int:
    f = lambda: a
    g = lambda a: a + 1
    b = [a for a in [1, 2]]
    h = [g(c) for c in b]
    return f() + h[0]


def __main__() -> int:
    return 0

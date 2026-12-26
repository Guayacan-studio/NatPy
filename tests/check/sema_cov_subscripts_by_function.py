# Subscripts whose key is a function, and item dunders without the parameters: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import cython
from typing import Callable
from cython.libcpp import vector


def dbl(a: int) -> int:
    return a * 2


class NoKey:
    def __getitem__(self) -> int:
        return 1


class OnlyKey:
    def __getitem__(self, k: int) -> int:
        return 1

    def __setitem__(self, k: int) -> None:
        pass


class FnKey:
    def __getitem__(self, k: Callable[[int], int]) -> int:
        return k(1)


def function_keys(a: NoKey, b: OnlyKey, c: FnKey, d: dict[Callable[[int], int], int], e: dict[int, int], v: vector[cython.int], xs: list[int]) -> None:
    c[dbl]
    c[lambda q: q]
    d[dbl]
    bad[0]  # ERR name 'bad' is not defined


def function_keys_rejected(a: NoKey, b: OnlyKey, c: FnKey, d: dict[Callable[[int], int], int], e: dict[int, int], v: vector[cython.int], xs: list[int]) -> None:
    a[1]  # ERR 'NoKey.__getitem__' has no parameter for the key of a subscript
    b[1] = 2  # ERR 'OnlyKey.__setitem__' has no parameter for the key and the value of a subscript
    c[1]  # ERR incompatible type: 'int' is not assignable to 'Callable[[int], int]'  # ERR subscript key of type 'int' does not match 'FnKey's item dunder key parameter of type 'Callable[[int], int]'
    e[dbl]  # ERR incompatible key type: 'function' is not assignable to 'int'
    v[dbl]  # ERR 'cython.libcpp.vector[cython.int]' is indexed with an integer, not 'function'
    xs[dbl]  # ERR subscript key of type 'function' is neither 'int' nor a 'SupportsIndex'/'slice' (unions.md §4)
    b[dbl]  # ERR incompatible type: 'Callable[[int], int]' is not assignable to 'int'  # ERR subscript key of type 'function' does not match 'OnlyKey's item dunder key parameter of type 'int'
    xs[lambda: 1]  # ERR subscript key of type 'Callable[[], int]' is neither 'int' nor a 'SupportsIndex'/'slice' (unions.md §4)
    bad = missing  # ERR name 'missing' is not defined


def __main__() -> int:
    return 0

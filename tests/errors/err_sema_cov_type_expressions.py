# natpy-test: kind=error expect=error
# summary: type arguments go to what takes them, as many as it takes, and every other shape is no type expression
# expect-error: 'Plain' takes no type arguments
# expect-error: 'int' takes no type arguments
# expect-error: 'list[int]' takes no type arguments
# expect-error: a union needs at least one non-None member
# expect-error: unsupported type expression of kind 'List'
# expect-error: 'make' takes no type arguments
# expect-error: 'KeyError' takes no type arguments
# expect-error: generic class 'dict' needs its type arguments here: 'dict[K, V]'
# expect-error: 'Number' takes no type arguments
# expect-error: unresolved type name 'Missing'
# expect-error: unresolved type name 'Gone'
# expect-error: 'Pair[...]' expects 1 type argument(s), got 0
# expect-error: 'Box[...]' expects 1 type argument(s), got 2
# expect-error: type alias 'Endless' is defined in terms of itself
# expect-error: type alias 'Loop' is defined in terms of itself
# expect-error: '...' names no parameter types
# expect-error: unsupported type expression of kind 'Call'
# expect-error: unsupported type expression of kind 'Tuple'
# expect-error: unsupported type expression shape
# expect-error: unsupported binary type expression
# expect-error: a literal cannot be used as a type expression
# expect-error: a string cannot be used as a type expression: write 'x' without the quotes
# expect-error: unresolved type 'nope' in module 'cython'
# expect-error: unresolved type 'Nope' in module 'math'
# expect-error: unresolved type 'nope' in module 'builtins'
# expect-error: unresolved type 'nope' in module 'enum'
# expect-error: unresolved type name 'nothing'
# expect-error: 'Num2[...]' expects 1 type argument(s), got 0
# expect-error: generic class 'list' needs its type arguments here: 'list[T]'
# expect-error: generic class 'Box' needs its type arguments here: 'Box[T]'
# expect-error: generic class 'Itself' needs its type arguments here: 'Itself[T]'
# expect-error: type argument 'str' is not a member of the constraint set of type parameter 'N' of 'Num' -- must be one of (int, float)
# expect-error: a 'Callable' lists its parameter types, then names its result: 'Callable[[A, B], R]'
from __future__ import annotations

import builtins
import enum
import math
import cython
from array import typecodes
from collections.abc import Iterator
from copy import copy
from cython import nothing
from typing import Callable, Final, Optional, Union

type Pair[T] = tuple[T, T]
type Endless[T] = list[Endless[T]]
type Loop = list[Loop]
type Number = int


class Plain:
    pass


class Box[T]:
    pass


class Num[N: (int, float)]:
    pass


class Num2[N: (int, Gone)]:
    pass


class Itself[T = Itself]:
    pass


class BadDefault[T = Gone]:
    pass


class Holder:
    held: dict[str, list]

    def boxed(self) -> Box: ...


class KeyError:
    pass


def make() -> Plain:
    return Plain()


def not_generic(a: Plain[int], b: int[int], e: Number[int], f: list[int][int], g: make[int]) -> None: ...


def own_error(a: KeyError[int], b: dict, c: Union[()]) -> None: ...


def numbers() -> Plain[int]:
    yield 1


def more_numbers() -> make[int]:
    yield 1


def unknown(a: Missing[int], b: list[Gone], c: tuple[Gone, ...], d: Final[Gone], e: Optional[Gone], f: type[Gone]) -> None: ...


def counts(b: Pair[()], c: Box[int, int], d: Pair[Gone]) -> None: ...


def aliases(a: Endless[int], b: Loop) -> None: ...


def callables(a: Callable[..., int], b: Callable[[Gone], int], c: Callable[[int], Gone]) -> None: ...


def shapes(a: make()[int], b: Optional[int, str], c: [int], d: make().x.y, e: make().x[int], f: int + int) -> None: ...


def unions(a: Union[None], c: int | 1, d: tuple[int, "x"], e: int | (str + int)) -> None: ...


def modules(a: cython.nope, b: math.Nope, c: math.Nope[int], d: builtins.nope, e: enum.nope, f: nothing, g: nothing[int], h: cython.int[3]) -> None: ...


def constrained(a: Num[str], b: Num[int], c: Num2[int], d: BadDefault, e: Itself, f: Num2[()]) -> None: ...


def empty_callable(f: Callable[()]) -> None: ...


def __main__() -> int:
    return 0

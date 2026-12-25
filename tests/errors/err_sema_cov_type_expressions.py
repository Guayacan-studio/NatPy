# natpy-test: kind=error expect=error
# summary: type arguments go to what takes them, as many as it takes, and every other shape is no type expression
# expect-error: 'Plain' takes no type arguments
# expect-error: 'int' takes no type arguments
# expect-error: 'str' takes no type arguments
# expect-error: 'ValueError' takes no type arguments
# expect-error: 'list[int]' takes no type arguments
# expect-error: 'make' takes no type arguments
# expect-error: 'Number' takes no type arguments
# expect-error: unresolved type name 'Missing'
# expect-error: unresolved type name 'Gone'
# expect-error: 'Pair[...]' expects 1 type argument(s), got 2
# expect-error: 'Pair[...]' expects 1 type argument(s), got 0
# expect-error: 'Box[...]' expects 1 type argument(s), got 2
# expect-error: type alias 'Endless' is defined in terms of itself
# expect-error: type alias 'Loop' is defined in terms of itself
# expect-error: a 'Callable' lists its parameter types, then names its result: 'Callable[[A, B], R]'
# expect-error: '...' names no parameter types
# expect-error: unsupported type expression of kind 'Call'
# expect-error: unsupported type expression of kind 'Tuple'
# expect-error: unsupported type expression of kind 'List'
# expect-error: unsupported type expression shape
# expect-error: unsupported binary type expression
# expect-error: a union needs at least one non-None member
# expect-error: a literal cannot be used as a type expression
# expect-error: a string cannot be used as a type expression: write 'x' without the quotes
# expect-error: unresolved type 'nope' in module 'cython'
# expect-error: unresolved type 'Nope' in module 'math'
# expect-error: type argument 'str' is not a member of the constraint set of type parameter 'N' of 'Num' -- must be one of (int, float)
from __future__ import annotations

import math
import cython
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


def make() -> Plain:
    return Plain()


def not_generic(a: Plain[int], b: int[int], c: str[int], d: ValueError[int], e: Number[int], f: list[int][int], g: make[int]) -> None: ...


def unknown(a: Missing[int], b: list[Gone], c: tuple[Gone, ...], d: Final[Gone], e: Optional[Gone], f: type[Gone]) -> None: ...


def counts(a: Pair[int, int], b: Pair[()], c: Box[int, int], d: Pair[Gone]) -> None: ...


def aliases(a: Endless[int], b: Loop) -> None: ...


def callables(a: Callable[int], b: Callable[[int]], c: Callable[int, int], d: Callable[[int], int, int]) -> None: ...


def more_callables(a: Callable[..., int], b: Callable[[Gone], int], c: Callable[[int], Gone], d: Callable[[]]) -> None: ...


def shapes(a: make()[int], b: Optional[int, str], c: [int], d: make().x.y, e: make().x[int], f: int + int) -> None: ...


def unions(a: Union[None], b: Union[()], c: int | 1, d: tuple[int, "x"]) -> None: ...


def modules(a: cython.nope, b: math.Nope, c: math.Nope[int]) -> None: ...


def constrained(a: Num[str], b: Num[int]) -> None: ...


def __main__() -> int:
    return 0

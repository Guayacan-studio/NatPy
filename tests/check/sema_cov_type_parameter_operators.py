# Operators and calls that a type parameter's bound or constraint set does not give it, and None for a parameter without it.
from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from enum import Enum

from natpy import __opaque_body__, value_type


class A:
    pass


@value_type
@dataclass
class Below:
    x: int

    def __lt__(self, o: Below) -> bool:
        return self.x < o.x


class Kind(Enum):
    ONE = 1


class Scaled:
    def __mul__(self, o: int) -> Scaled:
        return self

    def __lt__(self, o: Scaled) -> bool:
        return True


class Event:
    def __iadd__(self, h: Callable[[int], None]) -> Event:
        return self


class Total:
    def __iadd__(self, h: int) -> Total:
        return self


def takes_two(a: int, b: int) -> None:
    pass


def shows(a: int) -> None:
    pass


def in_place_operands(e: Event, n: Total) -> None:
    e += takes_two  # ERR it takes 2 parameters, the slot passes 1
    e += lambda: 1  # ERR this lambda takes 0 parameters
    e += nope  # ERR name 'nope' is not defined
    e += 3  # ERR 'int' is not assignable to 'Callable[[int], None]'
    n += shows  # ERR 'Callable[[int], None]' is not assignable to 'int'
    e += None  # ERR cannot assign None to a value of type 'Callable'


def operand_of_a_bound[T: Scaled](x: T, c: A, s: str) -> None:
    x * c  # ERR '__mul__' of 'Scaled', the bound of type parameter 'T', does not take a 'A'
    x * s  # ERR '__mul__' of 'Scaled', the bound of type parameter 'T', does not take a 'str'
    x * None  # ERR does not take a 'None'
    x < c  # ERR cannot compare incompatible types 'Scaled' and 'A' with '<'
    c < x  # ERR cannot compare incompatible types 'A' and 'Scaled' with '<'
    x < 3  # ERR '<' not supported between 'T' and 'int'


def items() -> Iterator[int]:
    yield 1


def generators_beside_an_object(o: object, k: Below) -> None:
    items() < o  # ERR cannot compare 'Generator[int]' and 'object' with '<'
    max(items(), [])  # ERR 'max()' arguments must all have the same type
    (n for n in [1]) < o
    o > (n for n in [1])
    (n for n in [1]) < k  # ERR '<' not supported between 'list[int]' and 'Below'


def another_value_of_the_bound[T: Scaled](x: T) -> T:
    return Scaled()  # ERR 'Scaled' is not assignable to 'T'


def unbounded[T](x: T, xs: list[T]) -> None:
    x[0]  # ERR '__getitem__' is not available on type parameter 'T'
    x[0] = 1  # ERR '__setitem__' is not available on type parameter 'T'
    -x  # ERR '__neg__' is not available on type parameter 'T'
    +x  # ERR '__pos__' is not available on type parameter 'T'
    [1, 2][x]  # ERR subscript key of type 'T' is neither 'int' nor a 'SupportsIndex'/'slice'
    sum(xs)  # ERR type argument 'T' may be a type outside the constraint set of type parameter 'T' of 'sum' -- constrain it to (int, float)


def bounded[T: A](x: T, xs: list[T]) -> None:
    ~x  # ERR '__invert__' is not available on type parameter 'T': its bound 'A' does not declare it
    b"ab"[x]  # ERR subscript key of type 'T' is neither 'int' nor a 'SupportsIndex'/'slice'
    sum(xs)  # ERR type argument 'T' may be a type outside the constraint set


def constrained[T: (int, float), S: (int, str)](x: T, s: S, xs: list[S]) -> None:
    ~x  # ERR '__invert__' is not available on every type in the constraint set of 'T' (int, float)
    [1, 2][x]  # ERR subscript key of type 'T' is neither 'int' nor a 'SupportsIndex'/'slice'
    [1, 2][s]  # ERR subscript key of type 'S' is neither 'int' nor a 'SupportsIndex'/'slice'
    divmod(s, s)  # ERR '__divmod__' is not available on every type in the constraint set of 'S' (int, str)
    divmod(nope, x)  # ERR name 'nope' is not defined
    sorted(nope, key=lambda i: [1, 2][i])  # ERR name 'nope' is not defined  # ERR cannot infer the type of the lambda parameter 'i'
    sorted(nope, key=lambda i: -i)  # ERR name 'nope' is not defined  # ERR cannot infer the type of the lambda parameter 'i'
    sum(xs)  # ERR type argument 'S' may be a type outside the constraint set


def ordered[T: Below](x: T, y: T) -> bool:
    x < y
    x > y
    return x <= y  # ERR '__le__' is not available on type parameter 'T': its bound 'Below' does not declare it


# Only an instantiation judges such a body (cpp-glue.md).
@__opaque_body__
def judged_by_cpp[T](x: T, xs: list[T]) -> None:
    sum(xs)
    [1, 2][x]


def of_an_enum[K: Enum](k: K) -> None:
    [1, 2][k]  # ERR subscript key of type 'K' is neither 'int' nor a 'SupportsIndex'/'slice'


def defaults_of_a_lambda_called_in_place(n: int) -> None:
    (lambda a=+1: a)()  # ERR a lambda parameter cannot have a default value
    (lambda a=-n: a)()  # ERR a lambda parameter cannot have a default value
    (lambda a=(1,): a)()  # ERR a lambda parameter cannot have a default value


def none_for_an_object(f: Callable[[object], str]) -> None:
    def g(o: object) -> str:
        return str(o)

    f(None)  # ERR cannot assign None to a value of type 'object': its type is not nullable here
    g(None)  # ERR cannot assign None to a value of type 'object': its type is not nullable here
    g(o=None)  # ERR cannot assign None to a value of type 'object': its type is not nullable here


def __main__() -> int:
    return 0

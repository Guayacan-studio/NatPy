# Calls and subscripts of builtin classes, function attributes and descriptors: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import builtins
import cython
from typing import Callable, Iterator, Protocol


class Shape(Protocol):
    def area(self) -> int: ...


def fn(a: int) -> int:
    return a


def gen(n: int) -> Iterator[int]:
    yield n


def named[T](t: type[T]) -> int:
    return 1


def with_value[T](t: type[T], x: T) -> T:
    return x


def optional_class[T](x: T, t: type[T] | None = None) -> T:
    return x


def with_number[T](t: type[T], n: int) -> int:
    return n


def show(f: Callable[[int], object]) -> None:
    pass


def nothing_passed(f: Callable[[], object]) -> None:
    pass


def runtime_classes() -> None:
    named(ValueError)
    named(object)
    with_value(ValueError, ValueError("a"))
    with_value(object, 1)
    optional_class(fn)
    optional_class(ValueError("a"), ValueError)


def variable_tuples(b: bool) -> None:
    a = tuple[int, ...]([1])
    c = tuple[object, ...]()
    d = tuple[int, ...]([1], 2)  # ERR too many positional arguments to '__init__': expected at most 1, got 2
    e = tuple[int, ...](["a"])  # ERR incompatible type: 'str' is not assignable to 'int'


def class_values() -> None:
    named(type(1))  # ERR incompatible type: 'type' is not assignable to 'type[T]': nothing says which class it is
    with_number(type(1), 2)  # ERR incompatible type: 'type' is not assignable to 'type[T]': nothing says which class it is
    named(type(fn))  # ERR incompatible type: 'type' is not assignable to 'type[T]': nothing says which class it is


def function_attributes() -> None:
    fn.__qualname__()  # ERR '__qualname__' of a function is a 'str', which is not callable
    fn.__module__()  # ERR '__module__' of a function is a 'str', which is not callable


def subscripted_callees() -> None:
    builtins.tuple[int, str]()  # ERR 'tuple' takes no type arguments
    cython.pointer[cython.int]()


def generators_in_branches(b: bool) -> None:
    x = (None, gen(1)) if b else (1, gen(2))


def adapters() -> None:
    show(Shape)
    nothing_passed(zip)  # ERR zip() takes one to five iterables (0 given)


def keywords(b: bool) -> None:
    x = list([1], iterable=[2])  # ERR duplicate argument for parameter 'iterable' of '__init__' (supplied more than once, by position and/or keyword)  # ERR cannot infer the type arguments of 'list()' -- write them, e.g. 'list[object]()', or annotate the variable
    y = cython.cast(int, 1, typecheck=b)  # ERR cast() takes exactly 2 arguments: a type and a value


def __main__() -> int:
    return 0

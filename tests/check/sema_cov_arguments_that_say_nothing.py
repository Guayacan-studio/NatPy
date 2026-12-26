# Calls, constructions and operators whose operand has no type of its own, or one that fits nothing: one diagnostic each.
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import Protocol

from natpy import value_type


class A:
    pass


class B(A):
    pass


class Empty[T]:
    def get(self) -> T:
        raise ValueError()


@value_type
class Tag[T]:
    n: int


def typed[T, U: A](x: T, kind: type[U]) -> list[T]:
    return [x]


def a_class[T](t: type[T]) -> None:
    pass


# The slot asks for another type argument than C++ deduces.
def a_deduced_call() -> None:
    a: list[float] = typed(1, B)  # ERR cannot convert 'list[int]' to 'list[float]'


def a_lambda_called_with_too_few() -> None:
    h = lambda a, c: lambda b: a + b
    print(h(1)(2))  # ERR this lambda is missing the argument 'c'


def numbers_of_none() -> None:
    abs(None)  # ERR abs() argument must be a numeric primitive
    chr(None)  # ERR chr() argument must be an int
    max(None, None)  # ERR 'max()' arguments must all have the same type
    max(1, None)  # ERR 'max()' arguments must all have the same type
    x = None
    min(x, x)  # ERR 'min()' arguments must all have the same type


def empty_containers(xs: list[int], s: set[int], t: tuple[()]) -> None:
    set(()) | nope  # ERR name 'nope' is not defined
    list(()) | s  # ERR no matching operator overload for 'list | set'
    set(()) | xs  # ERR no matching operator overload for 'set | list'
    (1, 2) + nope  # ERR name 'nope' is not defined
    xs + list(nope)  # ERR name 'nope' is not defined  # ERR name 'nope' is not defined
    xs + list((), 1)  # ERR too many positional arguments
    [] + nope  # ERR name 'nope' is not defined
    a: set[object] = set(lambda x: x)  # ERR a function is not iterable
    d: set[object] = set(a=1)  # ERR unknown keyword argument 'a'
    e: list[int] = set(t)  # ERR incompatible type: 'set' is not assignable to 'list[int]'
    g: list[object] = list(iterable=xs)
    b: int = set(t)  # ERR incompatible type: 'set' is not assignable to 'int'
    c: Mapping[int, int] = set(t)  # ERR incompatible type: 'set' is not assignable to '_Mapping[int, int]'


# Only the name is reported, not what a container of its items could be next to another.
def containers_of_unknown_items() -> None:
    keys = [k for k in nope]  # ERR name 'nope' is not defined
    counts = {k: 1 for k in nope}  # ERR name 'nope' is not defined
    print(keys == ["a"], ["a"] == keys, counts.get("a"), counts.pop("a", None))


def dict_of[U](u: U, us: list[U], xs: list[int]) -> None:
    dict(u)  # ERR incompatible type: 'U' is not assignable to '_Iterable[tuple[K, V]]'
    dict(us)
    dict(xs)  # ERR its items are no tuples
    xs + u  # ERR '__radd__' is not available on type parameter 'U'


def dict_of_pairs[U: Iterable[tuple[int, int]]](u: U) -> None:
    dict(u)


def classes_as_arguments(u: type) -> None:
    a_class(type)  # ERR nothing says which class it is
    a_class(u)  # ERR nothing says which class it is


# A function in a set, where a tuple of functions is asked for.
def a_set_for_a_tuple() -> None:
    a: tuple[Callable[[int], int]] = {lambda x: x}  # ERR incompatible type: 'set[Callable[[int], int]]' is not assignable


def spread_tuples(t: tuple[int, int], xs: list[int]) -> None:
    a: tuple[int, int, int] = (None, *t)  # ERR cannot assign None to a value of type 'int'
    b: tuple[int, int] = (*t, 1)  # ERR 'tuple[int, int, int]' is not assignable to 'tuple[int, int]'
    c: tuple[int, int, int] = (*xs, 1)  # ERR '_VarTuple[int]' is not assignable to 'tuple[int, int, int]'


def numbers_of[T](xs: list[list[T]]) -> list[T]:
    return xs[0]


# The generator is held as an iterator: nothing of the display is open.
def a_generator_beside_a_spread() -> None:
    numbers_of((items(), *(1, 2)))  # ERR 'tuple[_Iterator[int], int, int]' is not assignable to 'list[list[T]]'


class Two[T, U]:
    def __init__(self, x: Iterable[T]) -> None:
        pass


# What the argument says of T alone is no pair of type arguments.
def one_of_two(pairs: list[tuple[int, str]]) -> None:
    a = Two(pairs)  # ERR cannot infer the type arguments of 'Two()'


def same[T](x: T) -> T:
    return x


def items() -> Iterator[int]:
    yield 1


def bare_type_arguments() -> None:
    same[Iterable](items())  # ERR '_Iterable' does not say what it yields: write 'Iterable[int]'
    a: Empty[Empty[int]] = Empty[Empty]()  # ERR cannot convert 'Empty[Empty]' to 'Empty[Empty[int]]'


class Scaled(Protocol):
    def by(self, x: int = 0, *, a: int = 1, b: int = 2) -> int: ...


def left_out[T: Scaled](x: T) -> int:
    return x.by(b=3)  # ERR this call leaves out parameter 'x' of 'Scaled.by' ahead of another argument


def no_tag[T](a: Tag[T] | None = ()) -> int:  # ERR incompatible type: 'tuple' is not assignable to 'Tag[T]'
    return 1


def exceptions_as_classes(e: ValueError, t: type[A]) -> None:
    x: type = e  # ERR incompatible type: 'ValueError' is not assignable to 'type'
    y: type[A] = e  # ERR incompatible type: 'ValueError' is not assignable to 'type[A]'
    z: ValueError = t  # ERR incompatible type: 'type[A]' is not assignable to 'ValueError'


# A generic class needs its type arguments in a variable too.
def bare_generics(b: bool) -> None:
    a: list = [1]  # ERR generic class 'list' needs its type arguments here: 'list[T]'
    c: Empty = Empty()  # ERR generic class 'Empty' needs its type arguments here: 'Empty[T]'
    d: dict[str, set] = {}  # ERR generic class 'set' needs its type arguments here: 'set[T]'


TABLE: dict = {"a": 1}  # ERR generic class 'dict' needs its type arguments here: 'dict[K, V]'


class Node[T]:
    x: T

    def __init__(self, x: T) -> None:
        self.x = x

    def own(self) -> T:
        me: Node = self
        return me.x


def __main__() -> int:
    return 0

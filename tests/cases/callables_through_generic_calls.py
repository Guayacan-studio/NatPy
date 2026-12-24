# natpy-test: kind=case expect=run
# summary: a generic call whose callables bind each other's types (compose), generic functions and builtins passed to
#   it, functions compared with Callable values, and displays of tuples of different lengths
# exercises: 01-type-system/generics.md, 02-runtime-library/tuple.md
from __future__ import annotations

from collections.abc import Callable, Iterable

from test_registry import ITestRegistry


def double(x: int) -> int:
    return x * 2


def compose[A, B, C](f: Callable[[A], B], g: Callable[[B], C]) -> Callable[[A], C]:
    return lambda x: g(f(x))


def then[A, B, C](x: A, f: Callable[[A], B], g: Callable[[B], C]) -> C:
    return g(f(x))


def first[T](xs: Iterable[T]) -> T:
    for x in xs:
        return x
    raise ValueError("empty")


def same[T](x: T) -> T:
    return x


def run(*fs: Callable[[int], int]) -> int:
    x = -3
    for f in fs:
        x = f(x)
    return x


def test_callables_bind_each_other() -> None:
    assert compose(double, lambda q: q + 1)(4) == 9 and compose(double, str)(4) + "!" == "8!"
    assert then(3, lambda a: str(a), lambda b: b + "?") == "3?" and then("ab", len, double) == 4
    assert run(abs, double) == 6


def test_generic_functions_as_values() -> None:
    xs = [[1, 2], [3]]
    assert list(map(sum, xs)) == [3, 3] and list(map(max, xs)) == [2, 3] and list(map(first, xs)) == [1, 3]
    assert sorted([3, 1], key=same) == [1, 3]


def test_tuples_of_different_lengths() -> None:
    a: tuple[int, ...] = (1, 2)
    xs = [a, (0,)]
    assert xs[1] < xs[0]
    ys = [(1,), (1, 2), (0, 5, 6)]
    assert sorted(ys) == [(0, 5, 6), (1,), (1, 2)] and max(ys) == (1, 2)
    d = {"a": (1,), "b": (1, 2)}
    assert d["b"][1] == 2 and len(d["a"]) == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_callables_bind_each_other, test_callables_bind_each_other.__name__)
    registry.add_test_method(test_generic_functions_as_values, test_generic_functions_as_values.__name__)
    registry.add_test_method(test_tuples_of_different_lengths, test_tuples_of_different_lengths.__name__)

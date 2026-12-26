# natpy-test: kind=case expect=run
# summary: generator functions and generator methods (instance, static, class, overridden) as values of a `Callable` that returns
#   an iterator: in variables, displays, arguments, nullable slots and lambdas
# exercises: 03-semantics/control-flow.md, 03-semantics/functions-and-calls.md
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator

from test_registry import ITestRegistry


class Counting:
    def m(self, n: int) -> Iterator[int]:
        for i in range(n):
            yield i

    def f(self, n: int) -> Iterable[int]:
        return [n]


class CountingOn(Counting):
    def m(self, n: int) -> Iterator[int]:
        for i in range(n):
            yield i + 1

    def f(self, n: int) -> Iterator[int]:
        yield n


def free(n: int) -> Iterator[int]:
    yield n


def use(f: Callable[[int], Iterator[int]]) -> int:
    return sum(f(3))


def test_generator_methods() -> None:
    b: Counting = CountingOn()
    h = b.m
    k = b.f
    f = free
    g: Callable[[int], Iterable[int]] = b.m
    z: Callable[[int], Iterable[int]] = free
    w: Callable[[int], Iterator[int]] = lambda n: free(n + 1)
    print([sum(q(2)) for q in [free, b.m]])


def one(n: int) -> Iterator[int]:
    yield n


class Maker:
    def g(self, n: int) -> Iterator[int]:
        yield n * 10

    @staticmethod
    def s(n: int) -> Iterator[int]:
        yield n * 100

    @classmethod
    def c(cls, n: int) -> Iterator[int]:
        yield n * 1000


def total_of(f: Callable[[int], Iterator[int]] | None) -> int:
    return 0 if f is None else sum(f(3))


def test_generator_callables() -> None:
    a = Maker()
    w: Callable[[int], Iterator[int]] = lambda n: one(n)
    v: Callable[[int], Iterable[int]] = lambda n: one(n)
    fs: list[Callable[[int], Iterator[int]]] = [one, a.g, Maker.s, a.s, Maker.c, a.c, lambda q: one(q)]
    d: dict[str, Callable[[int], Iterator[int]] | None] = {"a": one, "b": None, "c": a.g}
    print([sum(f(2)) for f in fs], sum(w(1)), sum(v(2)), total_of(a.g), total_of(Maker.s), total_of(None), total_of(one), a.g == a.g, sorted(d))
    h = a.g if len(fs) > 2 else one
    print(sum(h(1)))
    x: Callable[[int], Iterator[int]] = lambda n: one(n + 1)
    print(sum(x(1)))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_generator_methods, test_generator_methods.__name__)
    registry.add_test_method(test_generator_callables, test_generator_callables.__name__)

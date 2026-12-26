# natpy-test: kind=case expect=run
# summary: values converted on their way into a slot: what a generator yields, what `*args` and keyword-only parameters take
#   (subclasses, numbers, generators, None), the result of a call that returns nothing in lists and dicts, and defaults with
#   a None among a tuple's items
# exercises: 01-type-system/nullability.md, 03-semantics/functions-and-calls.md
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field

from test_registry import ITestRegistry


class Base:
    n: int = 1


class Sub(Base):
    pass


def g(n: int) -> Iterator[int]:
    for i in range(n):
        yield i


def nada() -> None:
    pass


def bases(k: int) -> Iterator[Base | None]:
    yield Sub()
    yield None
    yield Sub() if k else None
    yield Base()


def seqs(k: int) -> Iterator[Sequence[int] | None]:
    yield [k, 2]
    yield (1, 2)
    yield None


def nums(k: int) -> Iterator[float]:
    yield k
    yield 1.5


def optnums(k: int) -> Iterator[float | None]:
    yield k
    yield None


def its(k: int) -> Iterator[Iterable[int] | None]:
    yield g(k)
    yield [1]


def fns(k: int) -> Iterator[Callable[[int], int] | None]:
    yield abs
    yield lambda q: q + k
    yield None


def only(*, x: Iterable[int], y: float = 0, z: Iterator[int] | None = None, b: Base | None = None, o: object | None = None) -> str:
    return f"{sum(x)} {y + 0.5} {z is None} {b is None} {o}"


def many(*xs: float) -> str:
    return str(sum(xs) + 0.5)


def manyb(*xs: Base | None) -> int:
    return len([x for x in xs if x is not None])


def manyi(*xs: Iterable[int]) -> int:
    return sum(sum(x) for x in xs)


def manyo(*xs: object | None) -> str:
    return str(list(xs))


def test_yields_and_packed_arguments() -> None:
    k = 2
    print([b is None for b in bases(1)], [s is None for s in seqs(1)], [n + 0.5 for n in nums(k)], [n is None for n in optnums(k)])
    print([0 if i is None else sum(i) for i in its(3)], [f(3) if f is not None else 0 for f in fns(k)])
    print(only(x=g(3)), only(x=[k], y=k, z=g(2), b=Sub(), o=k), only(x=(1, 2), y=1, z=iter([1]), b=None, o=None), only(x={k: 1}, o=nada()))
    print(many(k, 1.5, k), many(1), many(), manyb(Sub(), None, Base()), manyi(g(3), [1, 2], (3,), {4}), manyo(k, None, "a", nada()))
    xs: list[object | None] = [nada(), k]
    xs.append(nada())
    xs[1] = nada()
    xs.insert(0, nada())
    xs += [nada()]
    d: dict[str, object | None] = {"a": nada()}
    d["b"] = nada()
    d.setdefault("c", nada())
    print(xs, sorted(d))


def slots(x: object | None = (1, None), y: object = [(None, "a")], z: list[object] = [(1, None)]) -> str:
    return f"{x} {y} {z}"


@dataclass
class Defaults:
    a: object = (None, 2)
    b: object | None = field(default=(None, None))
    c: tuple[int | None, str | None] = (None, None)


PAIR: object = (1, None)
PAIRS: dict[str, object | None] = {"a": (1, None), "b": None}


def made() -> object:
    return (None, 1)


def any_of(*xs: object, k: object | None = (None,)) -> str:
    return f"{xs[0]} {k}"


def test_defaults() -> None:
    r = Defaults()
    print(slots(), r.a, r.b, r.c, PAIR, PAIRS["a"], made(), any_of((None, 3)), any_of(1, k=(4, None)), any_of([None, 1]))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_yields_and_packed_arguments, test_yields_and_packed_arguments.__name__)
    registry.add_test_method(test_defaults, test_defaults.__name__)

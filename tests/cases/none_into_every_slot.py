# natpy-test: kind=case expect=run
# summary: None into every kind of slot (a field, a local, a return, an argument, a default, a display, a yield, a
#   closure's result, next()'s default, an unpacked target) whose type is a type parameter or a tuple of one nullable
#   item, where C++ could also build the tuple from the None
# exercises: 04-compiler-internals/conversion-ir.md, 01-type-system/nullability.md
from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace

from natpy import value_type
from test_registry import ITestRegistry

type One = tuple[int | None]


class Cell[T]:
    v: T | None

    def __init__(self, take: bool, x: T) -> None:
        self.v = None
        if take:
            self.v = x

    def clear(self) -> None:
        self.v = None

    def give(self, d: T | None) -> T | None:
        return d

    def none(self) -> T | None:
        return self.give(None)

    def local(self, x: T, take: bool) -> T | None:
        y: T | None = None
        if take:
            y = x
        else:
            y = None
        return y

    def pick(self, x: T, take: bool) -> T | None:
        return x if take else None

    def many(self, x: T) -> list[T | None]:
        xs: list[T | None] = [None, x]
        xs.append(None)
        xs[0] = None
        return xs

    def keyed(self, x: T) -> dict[str, T | None]:
        d: dict[str, T | None] = {"a": None, "b": x}
        d["c"] = None
        return d

    def pair(self, x: T) -> tuple[T | None, int]:
        t: tuple[T | None, int] = (None, 1)
        return t

    def items(self, x: T) -> Iterator[T | None]:
        yield None
        yield x

    def nested(self, x: T) -> T | None:
        def inner(a: T | None = None) -> T | None:
            return a

        return inner()

    def lam(self) -> T | None:
        f: Callable[[], T | None] = lambda: None
        return f()

    def nxt(self, xs: list[T]) -> T | None:
        return next(iter(xs), None)

    def nxtg(self, xs: list[T]) -> T | None:
        return next((x for x in xs if False), None)

    def kw(self, x: T, *, d: T | None = None, e: T | None) -> T | None:
        return d if x is None else e


@dataclass
class Rec:
    a: One | None = None
    b: int = 0


@value_type
@dataclass
class Val:
    a: One | None = None
    b: int = 0


GLOBAL: One | None = None


def plain(a: One | None, *, k: One | None = None) -> One | None:
    a = None
    f: Callable[[One | None], int] = lambda q: 1 if q is None else 2
    print(f(None))

    def inner(z: One | None = None) -> One | None:
        return z

    print(inner(), inner(None))
    ok = a is None
    c: One | None = None if ok else (1,)
    print(c, k)
    return None


def gen() -> Iterator[One | None]:
    yield None
    yield (None,)


def many(*xs: One | None, **kw: One | None) -> int:
    return sum(1 for x in xs if x is None) + sum(1 for x in kw.values() if x is None)


def run[T](x: T) -> None:
    c = Cell[T](False, x)
    c.clear()
    print(c.v is None, c.none() is None, c.local(x, False) is None, c.pick(x, False) is None)
    print([y is None for y in c.many(x)], sorted([k for k, w in c.keyed(x).items() if w is None]), c.pair(x)[0] is None)
    print([y is None for y in c.items(x)], c.nested(x) is None, c.lam() is None, c.nxt([]) is None, c.nxtg([x]) is None)
    print(c.kw(x, e=None) is None)


def test_none_into_slots_of_a_type_parameter() -> None:
    run(3)
    run("a")
    run([1])
    one: One = (None,)
    run(one)


def test_none_into_slots_of_a_tuple_of_one_nullable() -> None:
    one: One = (None,)
    many_ones: tuple[One | None, int] = (None, 1)
    print(many_ones)
    print(plain(None), plain(None, k=None), [y for y in gen()])
    print(many(None, (None,), None, z=None))
    r = Rec(None, 1)
    print(r, replace(r, a=None), Rec(b=2), Rec(a=None))
    v = Val((3,), 1)
    print(v, replace(v, a=None), Val(b=2))
    print(GLOBAL, None in [one], GLOBAL == None, r.a == None)
    d: dict[str, One | None] = {}
    print(d.get("x", None), d.setdefault("q", None), d.pop("q", None))
    r.a = None
    v.a = None
    print(r, v)
    p: One | None = (1,)
    q: list[int] | None = [1]
    p, q = None, None
    print(p, q)
    p = q = None
    print(p is None, q is None)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_none_into_slots_of_a_type_parameter, test_none_into_slots_of_a_type_parameter.__name__)
    registry.add_test_method(
        test_none_into_slots_of_a_tuple_of_one_nullable, test_none_into_slots_of_a_tuple_of_one_nullable.__name__
    )

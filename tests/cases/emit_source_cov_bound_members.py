# natpy-test: kind=case expect=run
# summary: a type parameter's operators, subscripts and methods as values, by a class, a value type or a protocol as its
#   bound; a bare `self` in every nullable slot of a base; constants read through `cls`; casts of nullable values
# exercises: 01-type-system/generics.md, 01-type-system/nullability.md, 01-type-system/classes-inheritance.md
from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Final, Protocol, cast
from natpy import value_type
from test_registry import ITestRegistry


class Num:
    LIMIT: Final[int] = 5
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def m(self) -> int:
        return self.n

    def add(self, a: int, b: int = 2) -> int:
        return self.n + a + b

    def __truediv__(self, o: int) -> int:
        return self.n + o

    def __rtruediv__(self, o: int) -> int:
        return self.n - o

    def __mod__(self, o: int) -> int:
        return self.n * o

    def __getitem__(self, i: int) -> int:
        return self.n * i

    def __setitem__(self, i: int, v: int) -> None:
        self.n = i + v

    def __hash__(self) -> int:
        return self.n

    def own_hash(self) -> int:
        return hash(self)

    @classmethod
    def limit(cls) -> int:
        return cls.LIMIT


class Neg(Num):
    def m(self) -> int:
        return -self.n

    def into(self, f: Callable[[Num], int], g: Callable[[Num | None], int]) -> int:
        xs: list[Num | None] = [self, None]
        xs.append(self)
        d: dict[str, Num | None] = {"a": self}
        d["b"] = self
        t: tuple[Num, Num | None] = (self, self)
        return f(self) + g(self) + len(xs) + len(d) + len(t) + total(self) + total(self, None, self) + by_name(a=self, b=None)

    def back(self) -> Num | None:
        return self


@value_type
@dataclass
class Vec:
    n: int

    def m(self) -> int:
        return self.n

    def __truediv__(self, o: int) -> int:
        return self.n + o

    def __getitem__(self, i: int) -> int:
        return self.n * i

    def count(self) -> int:
        return len(held(self)) + several(self, None)


class HasM(Protocol):
    def m(self) -> int: ...


class Impl(HasM):
    def m(self) -> int:
        return 3


def total(*c: Num | None) -> int:
    return sum(x.n for x in c if x is not None)


def by_name(**c: Num | None) -> int:
    return sum(x.n for x in c.values() if x is not None)


def held(*c: object) -> list[object]:
    return list(c)


def several(*c: Vec | None) -> int:
    return len(c)


def by_class[T: Num](t: T) -> list[int]:
    h = t.m
    j: Callable[[int, int], int] = t.add
    out = [t / 2, 10 / t, t % 3, t[3], h(), j(1, 2)]
    t[1] = 4
    t[2] += 1
    out.append(t.n)
    return out


def by_value[T: Vec](t: T) -> list[int]:
    h = t.m
    return [t / 2, t[3], h()]


def by_protocol[T: HasM](t: T) -> int:
    h = t.m
    return h()


def by_sequence[T: Sequence[int]](t: T) -> str:
    return f"{t[0]} {t[-1]} {t[0:1]} {[x for x in t]}"


def maybe(n: int) -> int | None:
    return n if n > 0 else None


def maybe_vec(n: int) -> Vec | None:
    return Vec(n) if n > 0 else None


def gen(n: int) -> Iterator[int]:
    yield n
    yield n + 1


def casts() -> list[str]:
    y = maybe(2)
    out = [str(cast(object, maybe(1))), str(cast(object, y)), str(cast(object | None, maybe(0)))]
    out += [str(cast(object, maybe_vec(1))), str(cast(object, 3 + 1))]
    for x in cast(Iterator[int], gen(3)):
        out.append(str(x))
    return out


def test_bound_members() -> None:
    assert by_class(Num(4)) == [6, -6, 12, 12, 4, 7, 13]
    assert by_class(Neg(5)) == [7, -5, 15, 15, -5, 8, 13]
    assert by_value(Vec(3)) == [5, 9, 3]
    assert by_protocol(Impl()) == 3
    assert by_sequence([1, 2]) == "1 2 [1] [1, 2]"
    n = Neg(1)
    assert n.into(lambda c: c.n, lambda c: 5 if c is not None else 0) == 17
    assert n.back() is n and Num.limit() == 5 and n.limit() == 5 and Num(7).own_hash() == 7
    assert Vec(1).count() == 3
    assert str(casts()) == "['1', '2', 'None', 'Vec(n=1)', '4', '3', '4']"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_bound_members, test_bound_members.__name__)

# natpy-test: kind=case expect=run
# summary: generic classes with properties from several bases, a generic method abstract twice, private methods, wider
#   generators, final overloads
# exercises: 01-type-system/generics.md
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator
from typing import final

from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class P1[T]:
    @property
    def p(self) -> int:
        return 1


class P2[T]:
    @property
    def q(self) -> int:
        return 2


class N1:
    @property
    def r(self) -> int:
        return 3


class N2:
    @property
    def s(self) -> int:
        return 4


class G1[T](P1[T], P2[T]):
    pass


class G2[T](N1, N2):
    pass


class G3[T](G2[T], P1[T], ValueError):
    @property
    def p(self) -> int:
        return 9


class G5[T](G3[T], P2[T]):
    pass


class GE[T](ValueError):
    @property
    def ge(self) -> int:
        return 8


class GF[T](GE[T], P2[T]):
    pass


class G4[T](G2[T], N1):
    pass


class D[K, V](ABC):
    @abstractmethod
    def conv[U](self, k: K, u: U) -> U: ...
    def __helper(self) -> int:
        return 5

    def use(self) -> int:
        return self.__helper()

    def g(self) -> Iterable[V]:
        return []

    def g2(self, k: K) -> Iterable[K]:
        return [k]


class E[K, V](D[K, V]):
    @abstractmethod
    def conv[U](self, k: K, u: U) -> U: ...
    def g2(self, k: K, n: int = 2) -> Iterator[K]:
        for _ in range(n):
            yield k


class E2[K, V](E[K, V]):
    @abstractmethod
    def conv[U](self, k: K, u: U) -> U: ...
    def g2(self, k: K, n: int = 2) -> Iterator[K]:
        for _ in range(n + 1):
            yield k


class F2(E2[int, int]):
    def conv[U](self, k: int, u: U) -> U:
        return u


class F[K, V](E[K, V]):
    def conv[U](self, k: K, u: U) -> U:
        return u


class H[T](ABC):
    @abstractmethod
    def get(self) -> T: ...
    @final
    def ov(self, k: int | str) -> str:
        return "ov" + str(k)


class HI1:
    pass


class HI2(HI1):
    pass


class HI(H[HI2]):
    def get(self) -> HI2:
        return HI2()


def u(h: H[HI1]) -> str:
    return type(h.get()).__name__ + h.ov(1) + h.ov("z")


class HK[T](ABC):
    def h(self, *, q: list[T] = []) -> int:
        return len(q)


class HK2[T](HK[T]):
    def h(self, q: list[T] = [], z: int = 1) -> int:
        q.append(q[0]) if len(q) > 0 else None
        return len(q) + z


def over(d: D[int, int]) -> list[int]:
    return list(d.g2(6))


def hk(h: HK[int]) -> int:
    return h.h() + h.h(q=[1, 2])


def test_t3() -> None:
    assert show(
        G1[int]().p,
        G1[int]().q,
        G2[int]().r,
        G2[int]().s,
        G3[int]("x").p,
        G3[int]("x").s,
        G4[int]().r,
        G5[int]("y").q,
        G5[int]("y").p,
        GF[int]("z").ge,
        GF[int]("z").q,
    ) == ("1 2 3 4 9 4 3 2 9 8 2")
    f = F[int, str]()
    d: D[int, str] = f
    assert show(
        d.conv(1, "z"),
        d.use(),
        list(d.g()),
        list(d.g2(4)),
        list(f.g2(4, 3)),
        over(F2()),
        list(F2().g2(1, 1)),
        u(HI()),
        hk(HK2[int]()),
        hk(HK[int]()),
    ) == ("z 5 [] [4, 4] [4, 4, 4] [6, 6, 6] [1, 1] HI2ov1ovz 5 2")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_t3, test_t3.__name__)

# natpy-test: kind=case expect=run
# summary: wider overrides in generic classes: *args and **kwargs of a type parameter, hoisted defaults
# exercises: 01-type-system/classes-inheritance.md §5d
from __future__ import annotations

from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class A[T]:
    def v(self, *xs: T) -> str:
        return "A" + str(len(xs))

    def k(self, **xs: T) -> str:
        return "A" + str(len(xs))

    def h(self, x: T, xs: list[T] = []) -> str:
        xs.append(x)
        return "A" + str(len(xs))

    def z(self, x: int) -> str:
        return "Az"

    @staticmethod
    def n(x: int) -> int:
        return x

    @staticmethod
    def n2(x: int) -> int | None:
        return x

    def go(self) -> str:
        return str(self.n2(3))


class B(A[int]):
    def v(self, *xs: int, b: int = 1) -> str:
        return "B" + str(len(xs)) + str(b)

    def k(self, a: str = "", /, **xs: int) -> str:
        return "B" + str(len(xs))

    @staticmethod
    def n2(x: int) -> int:
        return x + 1


class C[T](A[T]):
    def v(self, *xs: T, b: int = 1) -> str:
        return "C" + str(len(xs)) + str(b)

    def h(self, x: T, xs: list[T] = [], *, q: list[T] = []) -> str:
        q.append(x)
        return "C" + str(len(xs)) + str(len(q))

    def z(self, x: int, xs: list[T] = []) -> str:
        return "Cz" + str(len(xs))


class K2[K](A[K]):
    def h(self, x: K, xs: list[K] = [], z: int = 1) -> str:
        return "K2" + str(len(xs)) + str(z)


def go(a: A[int]) -> str:
    return a.v(1, 2) + a.k(z=3) + a.h(1) + a.h(2) + a.z(3) + a.go()


def test_c2() -> None:
    assert show(go(A[int]()), go(B()), go(C[int]()), go(K2[int]())) == (
        "A2A1A1A2Az3 B21B1A3A4Az4 C21A1C01C02Cz03 A2A1K201K201Az3"
    )


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_c2, test_c2.__name__)

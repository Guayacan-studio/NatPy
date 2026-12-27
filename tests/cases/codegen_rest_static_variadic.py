# natpy-test: kind=case expect=run
# summary: a static method redefined with *args, keyword-only parameters, a generator or no result, called through an
#   instance of a base
# exercises: 01-type-system/classes-inheritance.md §5e
from __future__ import annotations

from collections.abc import Iterable, Iterator

from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


SEEN: list[str] = []


class A:
    @staticmethod
    def st(*xs: int, k: int = 1) -> int:
        return 1

    @staticmethod
    def st2(x: int, *xs: int) -> int:
        return 1

    @staticmethod
    def gen(x: int) -> Iterator[int]:
        yield x

    @staticmethod
    def none(x: int) -> None:
        SEEN.append("A")

    @classmethod
    def kw(cls, x: int, y: int = 2) -> str:
        return "A"

    def go(self) -> str:
        self.none(1)
        return str(self.st(1, 2)) + str(self.st2(3, 4)) + str(list(self.gen(1))) + self.kw(1)


class B(A):
    @staticmethod
    def st(*xs: int, k: int = 1) -> int:
        return len(xs)

    @staticmethod
    def st2(*xs: int) -> int:
        return len(xs)

    @staticmethod
    def gen(x: int) -> Iterator[int]:
        yield x + 1
        yield 3

    @staticmethod
    def none(x: int) -> None:
        SEEN.append("B")

    @classmethod
    def kw(cls, x: int, y: int = 2, *a: int) -> str:
        return "B" + str(len(a))


class C(B):
    @staticmethod
    def st2(*xs: float) -> int:
        return len(xs) + 10

    @classmethod
    def kw(cls, x: int, y: int = 2, *rest: int, **kws: int) -> str:
        return "C"


def test_s6() -> None:
    xs: list[A] = [A(), B(), C()]
    assert show([x.go() for x in xs], SEEN) == ("['11[1]A', '22[2, 3]B0', '212[2, 3]C'] ['A', 'B', 'B']")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_s6, test_s6.__name__)

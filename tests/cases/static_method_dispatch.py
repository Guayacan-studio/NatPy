# natpy-test: kind=case expect=run
# summary: a static or class method called on, or read from, an instance is the one of the instance's class: redefined
#   with the same or another signature, two levels down, in generics, abstract; a call whose class nobody redefines stays direct
# exercises: 01-type-system/classes-inheritance.md
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable

from test_registry import ITestRegistry


class A:
    @staticmethod
    def make(x: int) -> str:
        return f"A{x}"

    @classmethod
    def build(cls, n: int, *, k: int = 2) -> str:
        return f"A{n}{k}"

    @staticmethod
    def odd(x: int) -> int:
        return x

    @staticmethod
    def text(s: str) -> int:
        return len(s)

    def go(self) -> str:
        return self.make(1) + self.build(3, k=4) + self.build(5) + str(self.text("abc"))

    def cb(self) -> Callable[[int], str]:
        return self.make


class B(A):
    @staticmethod
    def make(x: int, y: int = 7) -> str:
        return f"B{x}{y}"

    @classmethod
    def build(cls, n: float, *, j: int = 0, k: int = 2) -> str:
        return f"B{n > 1}{k}{j}"

    @staticmethod
    def odd(x: int, z: int) -> int:
        return x + z

    @staticmethod
    def text(s: str) -> int:
        return -len(s)


class C(B):
    @staticmethod
    def make(x: int, y: int = 7) -> str:
        return f"C{x}{y}"


class G[T]:
    @classmethod
    def nm(cls) -> str:
        return "G"

    @staticmethod
    def put(x: T) -> str:
        return "Gput"

    def show(self, x: T) -> str:
        return self.nm() + self.put(x)


class H[T](G[T]):
    @classmethod
    def nm(cls) -> str:
        return "H"


class K(H[int]):
    @staticmethod
    def put(x: int) -> str:
        return f"Kput{x}"


class M1:
    @staticmethod
    def who() -> str:
        return "M1"


class M2:
    @staticmethod
    def who() -> str:
        return "M2"


class X(M1, M2):
    pass


def side(log: list[int]) -> A:
    log.append(1)
    return A()


class Named(ABC):
    @staticmethod
    @abstractmethod
    def kind() -> str: ...

    @classmethod
    @abstractmethod
    def name(cls) -> str: ...

    def show(self) -> str:
        return self.kind() + self.name()


class Real(Named):
    @staticmethod
    def kind() -> str:
        return "real"

    @classmethod
    def name(cls) -> str:
        return "Real"


def test_redefined() -> None:
    out: list[str] = []
    for a in [A(), B(), C()]:
        b: A = a
        out.append(f"{b.go()} {b.make(9)} {b.cb()(8)} {b.text('zz')}")
    assert out == ["A1A34A523 A9 A8 2", "B17BTrue40BTrue20-3 B97 B87 -2", "C17BTrue40BTrue20-3 C97 C87 -2"]
    bb: B = C()
    assert [bb.make(1), bb.make(1, 2), B.make(3), C().build(2)] == ["C17", "C12", "B37", "BTrue20"]


def test_other_signature() -> None:
    ab = B()
    assert A.odd(1) == 1 and ab.odd(2, 3) == 5 and A().odd(3) == 3
    failed = False
    try:
        base: A = ab
        base.odd(4)
    except TypeError:
        failed = True
    assert failed


def test_generic_and_abstract() -> None:
    g: G[int] = K()
    assert [g.show(4), G[int]().show(1), g.nm(), H[str]().put("s")] == ["HKput4", "GGput", "H", "Gput"]
    n: Named = Real()
    assert n.show() == "realReal" and Real.kind() == "real"


def test_receiver_is_evaluated() -> None:
    log: list[int] = []
    assert side(log).make(1) == "A1" and side(log).text("a") == 1 and len(log) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_redefined, test_redefined.__name__)
    registry.add_test_method(test_other_signature, test_other_signature.__name__)
    registry.add_test_method(test_generic_and_abstract, test_generic_and_abstract.__name__)
    registry.add_test_method(test_receiver_is_evaluated, test_receiver_is_evaluated.__name__)

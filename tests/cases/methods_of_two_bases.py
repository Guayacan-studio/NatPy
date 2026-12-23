# natpy-test: kind=case expect=run
# summary: a class with two unrelated bases that both have a method, property, static method, or dunder takes the
#   first one's in its MRO, also through a reference to the second base, in a subclass, in generics, and as the
#   implementation of an abstract method of the other
# exercises: 01-type-system/classes-inheritance.md
from __future__ import annotations

from abc import ABC, abstractmethod
from test_registry import ITestRegistry


class M1:
    def who(self) -> str:
        return "M1"

    def scaled(self, x: int, by: int = 2) -> str:
        return f"M1 {x} {by}"

    def opts(self, *, k: int = 3) -> int:
        return k

    @property
    def tag(self) -> str:
        return "tag1"

    @staticmethod
    def kind() -> str:
        return "k1"

    @classmethod
    def label(cls, n: int) -> str:
        return f"l1 {n}"

    def __len__(self) -> int:
        return 1

    def __str__(self) -> str:
        return "str M1"

    def __eq__(self, o: object) -> bool:
        return isinstance(o, M1)

    def __hash__(self) -> int:
        return 11


class M2:
    def who(self) -> str:
        return "M2"

    def scaled(self, x: int) -> str:
        return f"M2 {x}"

    def opts(self, *, k: int = 3) -> int:
        return -k

    @property
    def tag(self) -> str:
        return "tag2"

    @staticmethod
    def kind() -> str:
        return "k2"

    @classmethod
    def label(cls, n: int) -> str:
        return f"l2 {n}"

    def __len__(self) -> int:
        return 2

    def __str__(self) -> str:
        return "str M2"

    def __eq__(self, o: object) -> bool:
        return False

    def __hash__(self) -> int:
        return 22

    def tell(self) -> str:
        return self.who() + self.tag + self.kind()


class X(M1, M2):
    pass


class Y(X):
    def who(self) -> str:
        return "Y" + super().who()

    def scaled(self, x: int, by: int = 2) -> str:
        return "Y" + super().scaled(x, by)


class Z(X):
    n: int = 5


def second(m: M2) -> list[str]:
    return [m.who(), m.scaled(7), m.tag, m.kind(), m.label(3), str(m), str(len(m)), str(m.opts()), str(m.opts(k=9)), m.tell()]


def test_first_base_wins() -> None:
    x = X()
    assert [x.who(), x.scaled(1), x.scaled(1, 4), x.tag, x.kind(), x.label(2)] == ["M1", "M1 1 2", "M1 1 4", "tag1", "k1", "l1 2"]
    assert len(x) == 1 and str(x) == "str M1" and x == X() and hash(x) == 11 and x.opts(k=4) == 4
    want = ["M1", "M1 7 2", "tag1", "k1", "l1 3", "str M1", "1", "3", "9", "M1tag1k1"]
    assert second(x) == want and second(Z()) == want
    assert second(M2()) == ["M2", "M2 7", "tag2", "k2", "l2 3", "str M2", "2", "-3", "-9", "M2tag2k2"]
    m: M2 = x
    assert m == X() and hash(m) == 11 and f"{m}" == "str M1"


def test_below() -> None:
    y = Y()
    m1: M1 = y
    m2: M2 = y
    assert [y.who(), m1.who(), m2.who(), m2.tell()] == ["YM1", "YM1", "YM1", "YM1tag1k1"]
    assert [y.scaled(1), m1.scaled(1, 3), m2.scaled(1)] == ["YM1 1 2", "YM1 1 3", "YM1 1 2"]


class Shape(ABC):
    @abstractmethod
    def draw(self, n: int) -> str: ...

    def twice(self) -> str:
        return self.draw(1) + self.draw(2)


class Drawing:
    def draw(self, n: int) -> str:
        return f"drawn{n} "


class Circle(Drawing, Shape):
    pass


class Named(Shape):
    def name(self) -> str:
        return "named"


class Solid(Shape):
    def draw(self, n: int) -> str:
        return f"solid{n} "


class Button(Named, Solid):
    pass


def test_abstract() -> None:
    s: Shape = Circle()
    assert s.twice() == "drawn1 drawn2 " and Circle().draw(3) == "drawn3 "
    b: Shape = Button()
    assert b.twice() == "solid1 solid2 "


class Src[T]:
    def item(self, x: T) -> T:
        return x

    def size(self) -> int:
        return 1


class Alt[T]:
    def item(self, x: T) -> T:
        return x

    def size(self) -> int:
        return 2


class Ints(Src[int], Alt[int]):
    pass


class Any2[T](Src[T], Alt[T]):
    pass


def test_generic() -> None:
    i = Ints()
    a: Alt[int] = i
    assert [i.size(), a.size(), i.item(3), a.item(4)] == [1, 1, 3, 4]
    g = Any2[str]()
    ga: Alt[str] = g
    assert g.item("a") + ga.item("b") == "ab" and ga.size() == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_first_base_wins, test_first_base_wins.__name__)
    registry.add_test_method(test_below, test_below.__name__)
    registry.add_test_method(test_abstract, test_abstract.__name__)
    registry.add_test_method(test_generic, test_generic.__name__)

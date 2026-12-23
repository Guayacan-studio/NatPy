# natpy-test: kind=case expect=run
# summary: the truth value of an object is its own class's, through a base that declares neither __bool__ nor __len__: in
#   conditions, not, and/or, bool(), any()/all(), filter(), comprehensions, generics and nullable values
# exercises: 03-semantics/dunder-methods.md, 01-type-system/classes-inheritance.md
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator

from test_registry import ITestRegistry


class A:
    pass


class C(A):
    def __bool__(self) -> bool:
        return False


class L(A):
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __len__(self) -> int:
        return self.n


class LB(L):
    def __bool__(self) -> bool:
        return self.n > 5


class Plain:
    pass


class PlainSub(Plain):
    pass


class Mixin:
    def __len__(self) -> int:
        return 0


class Mixed(A, Mixin):
    pass


class Shape(ABC):
    @abstractmethod
    def area(self) -> int: ...

    def tag(self) -> str:
        return "yes" if self else "no"


class Empty(Shape):
    def area(self) -> int:
        return 0

    def __bool__(self) -> bool:
        return self.area() > 0


class Unit(Shape):
    def area(self) -> int:
        return 1


class Raising(A):
    def __bool__(self) -> bool:
        raise ValueError("no truth")


def truth(a: A) -> bool:
    if a:
        return True
    return False


def truth_opt(a: A | None) -> str:
    return "T" if a else "F"


def truth_len(a: L) -> str:
    return "F" if not a else "T"


def truth_obj(a: object) -> str:
    return "T" if a else "F"


def first[T](xs: list[T], default: T) -> T:
    for x in xs:
        if x:
            return x
    return default


def drain(xs: list[A]) -> Iterator[int]:
    i = 0
    while i < len(xs) and xs[i]:
        yield i
        i += 1


def test_conditions() -> None:
    assert [truth(A()), truth(C()), truth(L(0)), truth(L(2)), truth(LB(3)), truth(LB(6))] == [
        True, False, False, True, False, True]
    assert [truth_opt(A()), truth_opt(C()), truth_opt(L(0)), truth_opt(None)] == ["T", "F", "F", "F"]
    assert [truth_len(L(1)), truth_len(L(0)), truth_len(LB(1)), truth_len(LB(9))] == ["T", "F", "F", "T"]
    assert [truth_obj(A()), truth_obj(C()), truth_obj(L(0))] == ["T", "F", "F"]
    assert not truth(Mixed()) and truth_opt(Mixed()) == "F"
    p: Plain | None = PlainSub()
    assert p and bool(p) and not (not p)
    shapes: list[Shape] = [Empty(), Unit()]
    assert [s.tag() for s in shapes] == ["no", "yes"]


def test_builtins() -> None:
    xs: list[A] = [A(), C(), L(0), L(4)]
    assert [bool(x) for x in xs] == [True, False, False, True]
    assert any(xs) and not all(xs) and not any([xs[1], xs[2]]) and all([xs[0], xs[3]])
    assert len(list(filter(lambda x: bool(x), xs))) == 2 and len([x for x in xs if x]) == 2
    assert first(xs[1:], xs[0]) is xs[3]
    assert (xs[1] or xs[3]) is xs[3] and (xs[1] and xs[3]) is xs[1] and (xs[0] and xs[2]) is xs[2]
    assert list(drain(xs)) == [0]


def test_raising() -> None:
    caught = ""
    try:
        truth(Raising())
    except ValueError as e:
        caught = str(e)
    assert caught == "no truth"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_conditions, test_conditions.__name__)
    registry.add_test_method(test_builtins, test_builtins.__name__)
    registry.add_test_method(test_raising, test_raising.__name__)

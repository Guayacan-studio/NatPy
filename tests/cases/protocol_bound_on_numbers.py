# natpy-test: kind=case expect=run
# summary: a type parameter bound by a Protocol of operators takes numbers and classes: an operand of another type than
#   the parameter's, `%`, `//`, `**` and `/`, unary operators and dunders called by name
# exercises: 01-type-system/generics.md §3, 03-semantics/operators-dunders.md

from __future__ import annotations
from typing import Protocol, final
from test_registry import ITestRegistry


class Q:
    def __init__(self, n: int) -> None:
        self.n = n

    n: int

    def __lt__(self, o: int) -> bool:
        return self.n < o

    def __gt__(self, o: int) -> bool:
        return self.n > o

    def __le__(self, o: float) -> bool:
        return self.n <= o

    def __ge__(self, o: float) -> bool:
        return self.n >= o

    def __add__(self, o: int) -> int:
        return self.n + o

    def __mod__(self, o: int) -> int:
        return self.n % o


class Orders(Protocol):
    def __lt__(self, o: int) -> bool: ...
    def __gt__(self, o: int) -> bool: ...
    def __le__(self, o: float) -> bool: ...
    def __ge__(self, o: float) -> bool: ...


class Adds(Protocol):
    def __add__(self, o: int) -> int: ...


class Mods(Protocol):
    def __mod__(self, o: int) -> float: ...


def orders[T: Orders](x: T) -> str:
    return f"{x < 3} {x > 3} {x <= 2.5} {x >= 2.5}"


def reflected[T: Orders](x: T) -> str:
    return f"{3 < x} {3 > x} {2.5 <= x} {2.5 >= x}"


def adds[T: Adds](x: T) -> int:
    return x + 3


def mods[T: Mods](x: T) -> float:
    return x % 3


class Text:
    def __lt__(self, o: str) -> bool:
        return o == "z"


class BeforeStr(Protocol):
    def __lt__(self, o: str) -> bool: ...


def before[T: BeforeStr](x: T) -> bool:
    return x < "z"


class M(Protocol):
    def __eq__(self, o: object) -> bool: ...
    def __ne__(self, o: object) -> bool: ...
    def __lt__(self, o: int) -> bool: ...
    def __le__(self, o: int) -> bool: ...
    def __gt__(self, o: int) -> bool: ...
    def __ge__(self, o: int) -> bool: ...
    def __bool__(self) -> bool: ...
    def __hash__(self) -> int: ...
    def __str__(self) -> str: ...
    def __repr__(self) -> str: ...
    def __format__(self, s: str) -> str: ...


class A(Protocol):
    def __add__(self, o: int) -> float: ...
    def __sub__(self, o: int) -> float: ...
    def __mul__(self, o: int) -> float: ...
    def __truediv__(self, o: int) -> float: ...
    def __floordiv__(self, o: int) -> float: ...
    def __mod__(self, o: int) -> float: ...
    def __pow__(self, o: int) -> float: ...
    def __neg__(self) -> float: ...
    def __pos__(self) -> float: ...
    def __abs__(self) -> float: ...


def m[T: M](x: T) -> str:
    c = [x.__eq__(3), x.__ne__(3), x.__lt__(3), x.__le__(3), x.__gt__(3), x.__ge__(3), x.__bool__()]
    return f"{c} {x.__hash__() == hash(x)} {x.__str__()} {x.__repr__()} {x.__format__('>5')} {x == 3} {x != 3}"


def a[T: A](x: T) -> list[float]:
    return [x.__add__(3), x.__sub__(3), x.__mul__(3), x.__truediv__(2), x.__floordiv__(2), x.__mod__(2), x.__pow__(2),
            x.__neg__(), x.__pos__(), x.__abs__(), x + 3, x - 3, x * 3, x / 2, x // 2, x % 2, x ** 2, -x, +x]


@final
class Only:
    pass


def only[T: Only](x: T) -> T:
    return Only()


def test_a_final_bound() -> None:
    first = Only()
    assert only(first) is not first and isinstance(only(first), Only)


def test_orderings() -> None:
    assert [orders(Q(2)), orders(4), orders(2.5)] == [
        "True False True False", "False True False True", "True False True True"]
    assert [reflected(Q(2)), reflected(4), reflected(2.5)] == [
        "False True False True", "True False True False", "False True True True"]
    assert before(Text()) and before("a") and not before("zz")


def test_arithmetic() -> None:
    assert [adds(Q(1)), adds(5), adds(True)] == [4, 8, 4]
    assert [mods(Q(5)), mods(5.5), mods(-5)] == [2, 2.5, 1]
    assert a(3) == [6, 0, 9, 1.5, 1, 1, 9, -3, 3, 3, 6, 0, 9, 1.5, 1, 1, 9, -3, 3]
    assert a(-2.5) == [0.5, -5.5, -7.5, -1.25, -2, 1.5, 6.25, 2.5, -2.5, 2.5, 0.5, -5.5, -7.5, -1.25, -2, 1.5, 6.25, 2.5, -2.5]


def test_dunders_by_name() -> None:
    assert m(3) == "[True, False, False, True, False, True, True] True 3 3     3 True False"
    assert m(2.5) == "[False, True, True, True, False, False, True] True 2.5 2.5   2.5 False True"
    assert m(False) == "[False, True, True, True, False, False, False] True False False     0 False True"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_a_final_bound, test_a_final_bound.__name__)
    registry.add_test_method(test_orderings, test_orderings.__name__)
    registry.add_test_method(test_arithmetic, test_arithmetic.__name__)
    registry.add_test_method(test_dunders_by_name, test_dunders_by_name.__name__)

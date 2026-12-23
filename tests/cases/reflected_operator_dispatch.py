# natpy-test: kind=case expect=run
# summary: an arithmetic operator asks the right operand's reflected dunder first when its class derives from the left one's
#   and redefines it: with static subclass and base types, several levels, generics, augmented assignment, divmod and every
#   operator form; a class that merely inherits the reflected dunder is asked second
# exercises: 03-semantics/operators-dunders.md, 01-type-system/classes-inheritance.md
from __future__ import annotations

from test_registry import ITestRegistry


class A:
    def __add__(self, o: A) -> str:
        return "A.add"

    def __radd__(self, o: A) -> str:
        return "A.radd"

    def __sub__(self, o: object) -> str:
        return "A.sub"

    def __truediv__(self, o: A) -> str:
        return "A.div"

    def __mod__(self, o: A) -> str:
        return "A.mod"

    def __divmod__(self, o: A) -> str:
        return "A.divmod"

    def __mul__(self, o: A) -> object:
        return "A.mul"


class OnlyReflected(A):
    def __radd__(self, o: A) -> str:
        return "R.radd"


class Inherits(OnlyReflected):
    pass


class Full(A):
    def __add__(self, o: A) -> str:
        return "F.add"

    def __radd__(self, o: A) -> str:
        return "F.radd"

    def __rsub__(self, o: object) -> str:
        return "F.rsub"

    def __rtruediv__(self, o: A) -> str:
        return "F.rdiv"

    def __rmod__(self, o: A) -> str:
        return "F.rmod " + super().__mod__(o)

    def __rdivmod__(self, o: A) -> str:
        return "F.rdivmod"

    def __rmul__(self, o: A) -> str:
        return "F.rmul"


class Fuller(Full):
    def __radd__(self, o: A) -> str:
        return "G.radd " + super().__radd__(o)


def add(x: A, y: A) -> str:
    return x + y


def test_add() -> None:
    a = A()
    r = OnlyReflected()
    f = Full()
    assert [a + r, a + a, r + a, r + r, a + Inherits(), r + Inherits()] == [
        "R.radd", "A.add", "A.add", "A.add", "R.radd", "A.add"]
    assert [f + f, a + f, f + a, r + f] == ["F.add", "F.radd", "F.add", "A.add"]
    assert [add(a, r), add(a, f), add(f, a), add(f, f), add(r, r), add(a, a)] == [
        "R.radd", "F.radd", "F.add", "F.add", "A.add", "A.add"]
    assert [add(f, Fuller()), add(a, Fuller()), f + Fuller(), Fuller() + f] == [
        "G.radd F.radd", "G.radd F.radd", "G.radd F.radd", "F.add"]


def test_other_operators() -> None:
    a = A()
    f: A = Full()
    assert [a - f, a / f, a % f, divmod(a, f), a * f] == ["F.rsub", "F.rdiv", "F.rmod A.mod", "F.rdivmod", "F.rmul"]
    assert [f - a, f / a, f % a, divmod(f, a), f * f] == ["A.sub", "A.div", "A.mod", "A.divmod", "A.mul"]
    assert a - 3 == "A.sub" and a - "x" == "A.sub"


class Vec:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

    def __add__(self, o: Vec) -> Vec:
        return Vec(self.x + o.x)


class Loud(Vec):
    def __radd__(self, o: Vec) -> Loud:
        return Loud(100 * (self.x + o.x))


class Summed(Vec):
    def __radd__(self, o: int) -> Vec:
        return self


def total(xs: list[Vec]) -> int:
    acc = Vec(0)
    for x in xs:
        acc += x
    return acc.x


def test_added_below() -> None:
    assert (Vec(1) + Loud(2)).x == 300 and (Loud(1) + Loud(2)).x == 3 and (Loud(1) + Vec(2)).x == 3
    assert total([Vec(1), Vec(2)]) == 3 and total([Vec(1), Loud(2)]) == 300
    assert (0 + Summed(4)).x == 4


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def __or__(self, o: Box[T]) -> str:
        return "Box.or"


class Lid[T](Box[T]):
    def __ror__(self, o: Box[T]) -> str:
        return "Lid.ror"


class IntLid(Lid[int]):
    def __ror__(self, o: Box[int]) -> str:
        return f"IntLid.ror {o.v}"


def test_generic() -> None:
    b = Box(1)
    lid: Box[int] = Lid(2)
    il: Box[int] = IntLid(3)
    assert [b | lid, b | il, lid | il, lid | b, b | b, Box("s") | Lid("t")] == [
        "Lid.ror", "IntLid.ror 1", "IntLid.ror 2", "Box.or", "Box.or", "Lid.ror"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_add, test_add.__name__)
    registry.add_test_method(test_other_operators, test_other_operators.__name__)
    registry.add_test_method(test_added_below, test_added_below.__name__)
    registry.add_test_method(test_generic, test_generic.__name__)

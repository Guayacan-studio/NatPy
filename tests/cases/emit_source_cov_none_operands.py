# natpy-test: kind=case expect=run
# summary: None from a literal, a variable, a call, a field, a getter, a conditional or a walrus as the operand, key,
#   needle or argument of a class's own dunders, forward and reflected, with the effects of what gives it
# exercises: 03-semantics/operators-dunders.md, 03-semantics/dunder-methods.md
from __future__ import annotations

from typing import overload

from natpy import value_type
from dataclasses import dataclass
from enum import Enum
from test_registry import ITestRegistry

LOG: list[str] = []


def note(*items: object | None) -> None:
    LOG.append(" ".join([str(x) for x in items]))


def taken() -> str:
    text = "; ".join(LOG)
    LOG.clear()
    return text


def z() -> None:
    note("z")


class A:
    def __sub__(self, o: int | None) -> int:
        return -1 if o is None else o

    def __rsub__(self, o: int | None) -> int:
        return -2 if o is None else o

    def __add__(self, o: str | None) -> str:
        return "none" if o is None else o

    def __radd__(self, o: str | None) -> str:
        return "rnone" if o is None else o

    def __truediv__(self, o: str | None) -> str:
        return "dnone" if o is None else o

    def __mul__(self, o: object | None) -> str:
        return "onone" if o is None else "o"

    def __or__(self, o: list[int] | None) -> int:
        return 0 if o is None else len(o)

    def __lt__(self, o: int | None) -> bool:
        return o is None

    def __gt__(self, o: int | None) -> bool:
        return o is None

    def __and__(self, o: tuple[int, str] | None) -> bool:
        return o is None

    def __contains__(self, o: str | None) -> bool:
        return o is None

    def __getitem__(self, o: int | None) -> int:
        return -3 if o is None else o

    def __setitem__(self, o: int | None, v: str | None) -> None:
        note("set", o, v)

    def __delitem__(self, o: int | None) -> None:
        note("del", o)

    def __isub__(self, o: int | None) -> A:
        note("isub", o)
        return self

    def __call__(self, o: int | None) -> int:
        return -4 if o is None else o


class B(A):
    pass


@value_type
@dataclass
class V:
    x: int

    def __sub__(self, o: int | None) -> int:
        return -1 if o is None else o

    def __rsub__(self, o: int | None) -> int:
        return -2 if o is None else o


class C(Enum):
    R = 1

    def __sub__(self, o: int | None) -> int:
        return -1 if o is None else o


class Holder:
    n: None

    def __init__(self) -> None:
        self.n = None

    @property
    def p(self) -> None:
        note("p")


class Me:
    def __getitem__(self, o: Me | None) -> int:
        return 0 if o is None else 1

    def __setitem__(self, o: Me | None, v: Me | None) -> None:
        note("me", o is None, v is None)

    def __contains__(self, o: Me | None) -> bool:
        return o is None

    def own(self) -> str:
        self[self] = self
        self[None] = self
        self[self] = None
        return f"{self[self]} {self[None]} {None in self} {self in self}"


class Chooses:
    def __init__(self) -> None:
        note("made")

    @overload
    def __rtruediv__(self, o: Chooses | None) -> str: ...
    @overload
    def __rtruediv__(self, o: str | None) -> str: ...
    def __rtruediv__(self, o: object | None) -> str:
        return "rn" if o is None else "r"

    @overload
    def __add__(self, o: Chooses | None) -> str: ...
    @overload
    def __add__(self, o: str | None) -> str: ...
    def __add__(self, o: object | None) -> str:
        return "an" if o is None else "a"

    def __radd__(self, o: Chooses | None) -> str:
        return "ran" if o is None else "ra"


@value_type
@dataclass(frozen=True)
class Shadowed:
    x: int

    def __add__(self, o: int) -> int:
        return o

    def __radd__(self, o: Shadowed | None) -> int:
        return -1 if o is None else 1


class Gen[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def __add__(self, o: T | None) -> str:
        return "g" if o is None else str(o)


def gen[T](a: T) -> int:
    return A() - z()


def operators() -> None:
    m = z() is None
    n = None
    a = A()
    note(a - n, A() - n, a - z(), n - A(), z() - a, A() - (None if m else None))
    note((None if m else None) - A(), a + n, a + z(), n + a, z() + a, a / n, a / z())
    note(a * n, a * z(), a | n, a | z(), a & n, a & z())
    note(a < n, a < z(), a > n, z() < a, n in a, z() in a, z() not in a)


def keys() -> None:
    m = z() is None
    n = None
    a = A()
    note(a[n], a[z()], a[None], a(n), a(z()))
    a[n] = n
    a[z()] = z()
    a[None] = None
    a[3] = None
    del a[None]
    del a[n]
    del a[z()]
    note(None in a, None not in a, a[None if m else None])
    note(Me().own())
    a -= n
    a -= z()
    a -= None if m else None


def values() -> None:
    m = z() is None
    n = None
    a = A()
    note(B() - n, n - B(), B() - z(), V(1) - n, V(1) - z(), n - V(1), z() - V(1), C.R - n, C.R - z())
    h = Holder()
    note(a - h.n, a - h.p, h.p - a)
    note(a - (z() or None), a - (z() if m else None), a - (w := None), a - (w := z()))
    note(gen(1))
    k: None = None
    note(a - k, k - a)
    f = lambda: z()
    note(a - f())


def chosen() -> None:
    n = None
    note(None / Chooses(), n / Chooses(), z() / Chooses())
    note(Chooses() + None, Chooses() + n, Chooses() + z())
    note(None + Chooses(), z() + Chooses(), Chooses() + "s", Chooses() + Chooses())
    note(None + Shadowed(1), n + Shadowed(1), z() + Shadowed(1), Shadowed(1) + 2)
    note(Gen[int](1) + None, Gen[str]("a") + z(), Gen[int](1) + 4)


def test_operators() -> None:
    LOG.clear()
    operators()
    assert taken() == (
        "z; z; z; -1 -1 -1 -2 -2 -1; z; z; z; -2 none none rnone rnone dnone dnone; z; z; z; "
        "onone onone 0 0 True True; z; z; z; z; True True True True True True False"
    )


def test_keys() -> None:
    LOG.clear()
    keys()
    assert taken() == (
        "z; z; z; -3 -3 -3 -4 -4; set None None; z; z; set None None; set None None; set 3 None; del None; "
        "del None; z; del None; True False -3; me False False; me True False; me False True; 1 0 True False; "
        "isub None; z; isub None; isub None"
    )


def test_values() -> None:
    LOG.clear()
    values()
    assert taken() == (
        "z; z; z; z; z; -1 -2 -1 -1 -1 -2 -2 -1 -1; p; p; -1 -1 -2; z; z; z; -1 -1 -1 -1; z; -1; -1 -2; z; -1"
    )


def test_chosen() -> None:
    LOG.clear()
    chosen()
    assert taken() == (
        "made; made; z; made; rn rn rn; made; made; made; z; an an an; made; z; made; made; made; made; "
        "ran ran a a; z; -1 -1 -1 2; z; g g 4"
    )


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_operators, test_operators.__name__)
    registry.add_test_method(test_keys, test_keys.__name__)
    registry.add_test_method(test_values, test_values.__name__)
    registry.add_test_method(test_chosen, test_chosen.__name__)

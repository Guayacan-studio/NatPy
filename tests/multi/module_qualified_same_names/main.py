# This module and `other` declare the same names: every reference has to reach the module it is written with.
from __future__ import annotations
import other
import other as o2
from other import plain
from dataclasses import dataclass, field, replace
from enum import Enum, IntEnum, StrEnum
from collections.abc import Callable
from typing import Final, cast
LIM: Final[int] = 1
var: int = 50
class K:
    b: str
    def __init__(self, b: str = "m") -> None:
        self.b = b
    @staticmethod
    def make() -> int:
        return 20
    @classmethod
    def build(cls) -> int:
        return 21
    def who(self) -> str:
        return "main"
class Err(Exception):
    pass
class Color(Enum):
    RED = "m-red"
class Lv(IntEnum):
    A = 1
class Nm(StrEnum):
    A = "m-a"
class Box[T]:
    v: T
    def __init__(self, v: T) -> None:
        self.v = v
    @staticmethod
    def tag() -> str:
        return "m-box"
@dataclass
class Rec:
    x: int = 30
    k: other.K = field(default_factory=other.K)
def f(n: int = LIM) -> int:
    return n
def g[T](x: T) -> str:
    return "m-g"
type Al = str

class Sub(other.K):
    def who(self) -> str:
        return super().who() + "-sub"

def raise_it(n: int) -> None:
    if n == 0:
        raise other.Err("o")
    if n == 1:
        raise Err("m")
    if n == 2:
        raise other.Err
    raise o2.Err("2")

def catch(n: int) -> str:
    try:
        raise_it(n)
    except other.Err as e:
        return "other:" + str(e)
    except Err as e:
        return "main:" + str(e)
    return "-"

def catch2(n: int) -> str:
    try:
        raise_it(n)
    except (other.Err, ValueError) as e:
        return "other"
    except Err:
        return "main"
    return "-"

def use(x: other.Al, k: other.K | None = None, h: Callable[[], int] = other.K.make) -> str:
    return f"{x} {k.who() if k is not None else None} {h()}"

def cls_of(o: object) -> str:
    return f"{type(o) is other.K} {type(o) is K} {type(o).__module__}"

def kind[T: other.K](t: T) -> str:
    return t.who()

def values_of_theirs() -> str:
    out = ""
    for c in other.Color:
        out += c.value
    return out + "".join([c.value for c in other.Color])


def ap(f: Callable[[int], int], n: int) -> int:
    return f(n)


# A generic body is defined in the header, where no import has an alias.
def in_a_header[T](x: T) -> int:
    h = plain
    return ap(plain, 2) + ap(other.f, 3) + h(1) + plain(2) + other.LIM


def __main__() -> int:
    assert (other.K().a, K().b, other.K.make(), K.make(), other.K.build(), K.build()) == (1, "m", 10, 20, 11, 21)
    assert (other.Color.RED.value, Color.RED.value, other.Lv.A, Lv.A) == ("o-red", "m-red", 7, 1)
    assert (other.Nm.A, Nm.A, other.Color("o-red").name, other.Lv(7) == other.Lv.A) == ("o-a", "m-a", "RED", True)
    assert (other.Box[int](1).v, Box[str]("s").v, other.Box("q").v) == (1, "s", "q")
    assert (other.Box[int].tag(), Box[int].tag()) == ("o-box", "m-box")
    assert (other.f(), f(), other.g(1), g(1), other.LIM, LIM, other.var, var) == (1100, 1, "o-g", "m-g", 100, 1, 5, 50)
    assert [catch(n) for n in range(4)] == ["other:o", "main:m", "other:", "other:2"]
    assert catch2(0) == "other" and catch2(1) == "main"
    assert use(3) == "3 None 10" and use(4, Sub()) == "4 other-sub 10" and kind(Sub()) == "other-sub"
    assert (other.Rec().x, Rec().x, Rec().k.a) == (3, 30, 1)
    assert cls_of(other.K()).startswith("True False") and cls_of(K()).startswith("False True")
    assert (issubclass(Sub, other.K), issubclass(Sub, K), issubclass(other.K, K)) == (True, False, False)
    o: object = other.K(9)
    assert cast(other.K, o).a == 9 and values_of_theirs() == "o-redo-red"
    fs: list[Callable[[], int]] = [other.K.make, K.make, other.K.build]
    assert [h() for h in fs] == [10, 20, 11]
    d: dict[other.Color, int] = {other.Color.RED: 1}
    assert d[other.Color.RED] == 1 and replace(other.Rec(), x=5).x == 5
    t: type[other.K] = other.K
    assert t.__name__ == "K" and in_a_header("x") == 1000 + 3 + 100 + 5
    return 0

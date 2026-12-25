# Entry module: the same references spelled through the declaring module and through the re-exporting one,
# plus the stdlib spellings (a function as a value, a classmethod through the module).
from __future__ import annotations

import collections.abc
import datetime
import facade
import os
import shapes
import typing
from typing import Callable


class Child(shapes.Base):
    pass


class ViaFacade(facade.Base):
    pass


def risky(flag: bool) -> None:
    if flag:
        raise shapes.Err("direct")
    raise facade.Err("facade")


def total(b: shapes.Box[int], f: facade.Box[int], xs: typing.Sequence[int], m: typing.Mapping[str, int],
          it: collections.abc.Iterable[int]) -> int:
    return b.v + f.v + len(xs) + len(m) + sum(it)


def spell(p: os.PathLike) -> str:
    return os.fspath(p)


def apply(fn: Callable[[int], int], n: int) -> int:
    return fn(n)


def apply_str(fn: Callable[[], str]) -> str:
    return fn()


# The class of the same name in `shapes` is another one.
class Twin:
    b: str

    def __init__(self) -> None:
        self.b = "b"


def which(o: object) -> str:
    if isinstance(o, shapes.Twin):
        return "theirs" + str(o.a)
    if isinstance(o, Twin):
        return "ours" + o.b
    return "both" if isinstance(o, (shapes.Base, str)) else "neither"


def __main__() -> int:
    assert [which(o) for o in (Twin(), shapes.Twin(), "s", 3)] == ["oursb", "theirs1", "both", "neither"]
    assert shapes.Level(2) == shapes.Level.HIGH
    assert total(shapes.Box[int](1), facade.Box[int](2), [1, 2], {"a": 1}, [3]) == 9
    assert spell("p/q") == "p/q"

    assert Child(2).get() == 2 and ViaFacade(3).get() == 3
    assert shapes.Base.make(1) == 101 and facade.Base.make(2) == 102
    assert shapes.Base.build(1) == 201 and facade.Base.build(2) == 202

    assert shapes.Color.RED.value == 1 and facade.Color.BLUE.value == 2
    assert shapes.Pt(1, 2).y == 2 and facade.Pt(3).x == 3

    assert shapes.helper(2) == 6 and facade.helper(3) == 9
    assert apply(shapes.helper, 4) == 12 and apply(facade.helper, 5) == 15
    assert shapes.LIMIT == 7 and facade.LIMIT == 7

    # stdlib symbols: a function as a value, a classmethod through the module
    cwd: Callable[[], str] = os.getcwd
    assert cwd() == os.getcwd() and apply_str(os.getcwd) == os.getcwd()
    assert datetime.date.fromordinal(738000).year == 2021

    assert isinstance(Child(1), shapes.Base) and isinstance(ViaFacade(1), facade.Base)
    for flag in (True, False):
        try:
            risky(flag)
        except shapes.Err as e:
            assert str(e) in ("direct", "facade")
    return 0

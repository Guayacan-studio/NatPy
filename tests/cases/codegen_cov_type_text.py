# natpy-test: kind=case expect=run
# summary: calls whose template arguments come from keyword-only parameters and `type[T]` parameters of several type
#   parameters; the known range of an int expression, with bit masks, negative operands and operators of a class
# exercises: 03-semantics/functions-and-calls.md, 01-type-system/generics.md, 03-semantics/operators-dunders.md §5
from __future__ import annotations

from test_registry import ITestRegistry


def pair_up[T, U](n: int, *, first: T, second: U) -> str:
    return f"{n} {first} {second}"


def keep[T, U](first: T, *, second: U, times: int = 1) -> str:
    return f"{first} {second} {times}"


def named[T, U](t: type[T], v: U, u: type[U]) -> str:
    return f"{t.__name__} {v} {u.__name__}"


def of_int[T](t: type[int], v: T, tag: str) -> str:
    return f"{t.__name__} {v} {tag}"


class Meter:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def __add__(self, k: int) -> int:
        return self.v + k


def empty[T](t: type[T]) -> list[T]:
    return []


def empties() -> str:
    a = empty(int)
    a.append(4)
    b = empty(bool)
    b.append(True)
    c = empty(float)
    c.append(2.5)
    d = empty(str)
    d.append("q")
    return f"{a} {b} {c} {d}"


def ranges(a: int, b: int, m: Meter) -> list[int]:
    out: list[int] = []
    for i in range(5):
        out.append((i & 3) + (a % 8 & b % 4))
        out.append((-i & 7) * 2)
        out.append((a & 15) + (b % 4 >> 1))
        out.append((-i >> 1) + 1)
        out.append((m + i) + 1)
        out.append(((i - 2) % 3) * 2 + (i - 2) // 3)
        out.append(-(i * 2) + (i if a > 1 else -i))
        out.append((-a if i > 2 else b) + 1)
        out.append(abs(i - 2) + len(out) * 2 + True)
        out.append((i & b) + (b & i))
        out.append((i + True) + 1)
    return out


def test_type_arguments() -> None:
    assert pair_up(1, first=2, second="x") == '1 2 x'
    assert pair_up(1, second=2.5, first=[3]) == '1 [3] 2.5'
    assert keep("a", second=1) == 'a 1 1'
    assert keep("a", second=[1], times=3) == 'a [1] 3'
    assert named(int, "x", str) == 'int x str'
    assert named(float, 1, int) == 'float 1 int'
    assert empties() == "[4] [True] [2.5] ['q']"
    assert of_int(int, 2.5, "t") == 'int 2.5 t'


def test_int_ranges() -> None:
    assert ranges(13, 6, Meter(4)) == (
        [0, 0, 14, 1, 5, 1, 0, 7, 19, 0, 2, 1, 14, 14, 0, 6, 3, -1, 7, 40, 0, 3, 2, 12, 14, 0, 7, 0, -2, 7, 61, 4,
        4, 3, 10, 14, -1, 8, 2, -3, -12, 84, 4, 5, 0, 8, 14, -1, 9, 4, -4, -12, 107, 8, 6])


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_type_arguments, test_type_arguments.__name__)
    registry.add_test_method(test_int_ranges, test_int_ranges.__name__)

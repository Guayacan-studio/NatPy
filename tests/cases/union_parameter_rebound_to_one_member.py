# natpy-test: kind=case expect=run
# summary: if isinstance(o, int): o = F(o) for o: F | int, with not, elif and else, in functions, methods and
#   operators
# exercises: 01-type-system/unions.md
from __future__ import annotations

from test_registry import ITestRegistry


class F:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def add(self, o: F | int) -> F:
        if isinstance(o, int):
            o = F(o)
        return F(self.n + o.n)

    def __mul__(self, o: F | int) -> F:
        if not isinstance(o, F):
            o = F(o)
        return F(self.n * o.n)


def text(x: int | str | list[int], sep: str = ",") -> str:
    """doc"""
    if isinstance(x, int):
        x = str(x)
    elif isinstance(x, list):
        x = sep.join(str(i) for i in x)
    else:
        x = x.upper()
    f = lambda: x + "."
    return x + sep + f()


def plain(x: int | str) -> int:
    if isinstance(x, str):
        return len(x)
    x += 1
    return x


def test_methods() -> None:
    assert F(1).add(2).n == 3 and F(1).add(F(3)).n == 4 and (F(2) * 4).n == 8 and (F(2) * F(5)).n == 10


def test_functions() -> None:
    assert text(3) == "3,3." and text("ab") == "AB,AB." and text([1, 2]) == "1,2,1,2."
    assert plain(3) == 4 and plain("abc") == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_methods, test_methods.__name__)
    registry.add_test_method(test_functions, test_functions.__name__)

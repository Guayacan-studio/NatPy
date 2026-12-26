# natpy-test: kind=case expect=run
# summary: a call that skips a defaulted parameter of a function with several C++ overloads passes the default as
#   that overload's type
# exercises: 03-semantics/functions-and-calls.md §3, §11, 01-type-system/unions.md

from __future__ import annotations
from typing import overload
from test_registry import ITestRegistry


def number(b: int = 2, c: float | int = 1, d: int = 3) -> str:
    return f"{b} {c} {d}"


def nullable(a: int | str = "x", b: int | None | str = None, c: int = 0) -> str:
    return f"{a} {b} {c}"


def handles(a: list[int] | dict[str, int] | None = None, b: str | bytes = "s", c: object | int = "o", d: int = 0) -> str:
    return f"{a is None} {b!r} {c} {d}"


def built(a: list[int] | str = [1], b: tuple[int, int] | int = (1, 2), d: int = 0) -> str:
    if isinstance(a, list):
        a.append(d)
    return f"{a} {b} {d}"


@overload
def stubbed(a: int = ..., b: float = ..., c: int = ...) -> str: ...
@overload
def stubbed(a: str, b: float = ..., c: int = ...) -> str: ...
def stubbed(a: int | str = 5, b: float = 2, c: int = 3) -> str:
    return f"{a} {float(b)} {c}"


class Box:
    text: str

    def __init__(self, a: float | str = 1.5, b: int | str = 4, c: int = 5) -> None:
        self.text = f"{a} {b} {c}"

    def show(self, a: int | str = 1, b: str | None = None, c: int = 5) -> str:
        return f"{a} {b} {c}"

    @staticmethod
    def make(a: int | float = 1, c: int = 5) -> str:
        return f"{a} {c}"


class Cell[T]:
    item: T

    def __init__(self, item: T) -> None:
        self.item = item

    def get(self, a: int | str = 1, other: T | None = None, c: int = 5) -> str:
        return f"{self.item} {a} {other is None} {c}"


def test_functions() -> None:
    assert [number(d=4), number(5, d=4), number(c=2.5), number(c=7.5, d=1)] == ["2 1 4", "5 1 4", "2 2.5 3", "2 7.5 1"]
    assert [nullable(c=4), nullable(b="z"), nullable(b=1, c=2)] == ["x None 4", "x z 0", "x 1 2"]
    assert [handles(d=1), handles(b=b"q", d=1), handles([1], d=2)] == ["True 's' o 1", "True b'q' o 1", "False 's' o 2"]
    assert [built(d=3), built(b=4), built("t", d=1)] == ["[1, 3] (1, 2) 3", "[1, 3, 0] 4 0", "t (1, 2) 1"]
    assert [stubbed(c=9), stubbed("q", c=9), stubbed()] == ["5 2.0 9", "q 2.0 9", "5 2.0 3"]


def test_methods() -> None:
    assert [Box(c=1).text, Box("a", c=1).text, Box(b="b").text] == ["1.5 4 1", "a 4 1", "1.5 b 5"]
    assert [Box().show(c=1), Box().show("a", c=1), Box().show(b="b")] == ["1 None 1", "a None 1", "1 b 5"]
    assert [Box.make(c=1), Box.make(2.5, c=1)] == ["1 1", "2.5 1"]
    assert [Cell(3).get(c=1), Cell("t").get("a", c=1), Cell(3).get(other=2)] == ["3 1 True 1", "t a True 1", "3 1 False 5"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_functions, test_functions.__name__)
    registry.add_test_method(test_methods, test_methods.__name__)

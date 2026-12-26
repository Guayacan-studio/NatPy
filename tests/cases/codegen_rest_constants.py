# natpy-test: kind=case expect=run
# summary: module constants: lengths of an enum, of a tuple built by unpacking and of a str, `not` of a str, an optional
#   tuple, a variable named like a builtin class; the class of a value whose type has no class of its own
# exercises: 03-semantics/modules.md §6.4a
from __future__ import annotations

from enum import Enum
from typing import Final

from test_registry import ITestRegistry

list: int = 3
A: Final = (1, 2)


class E(Enum):
    P = 1
    Q = 2


OF_ENUM: Final[int] = len(E)
NOT_TEXT: Final[bool] = not "a"
UNPACKED: Final[tuple[int, int]] = (*A,)
LONGER: Final[tuple[int, int, int]] = (*A, 3)
TEXT: Final[str] = "abc"
OF_TEXT: Final[int] = len(TEXT)
MAYBE: Final[tuple[int, int] | None] = (1, 2)
OF_MAYBE: Final[int] = len(MAYBE)


def test_constants() -> None:
    assert f"{OF_ENUM} {NOT_TEXT} {UNPACKED} {LONGER} {OF_TEXT} {OF_MAYBE}" == "2 False (1, 2) (1, 2, 3) 3 2"
    assert list == 3 and [1, 2] == [1] + [2]


def test_classes_of_values() -> None:
    kinds: dict[str, type[tuple[int, int]]] = {"t": type((1, 2))}
    assert kinds["t"].__name__ == "tuple" and type((1, 2)) is type((3, 4))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_constants, test_constants.__name__)
    registry.add_test_method(test_classes_of_values, test_classes_of_values.__name__)

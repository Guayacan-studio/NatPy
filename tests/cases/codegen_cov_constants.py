# natpy-test: kind=case expect=run
# summary: module constants: every operator natpy folds, over ints, floats and bools, which are 32-bit ints to C++; what it
#   leaves to import time (a shift past the width, a negative exponent, `/ // %`, a conditional, a call); tuples of
#   constants, and those of enums, strings and `None`; names a C++ library takes, and an enum member named `Value`
# exercises: 03-semantics/modules.md §6.4a, 03-semantics/classes-inheritance.md §2
from __future__ import annotations

from enum import Enum
from typing import Final

from test_registry import ITestRegistry


class Kind(Enum):
    Value = 1
    Other = 2


def one() -> int:
    return 1


class Shelf:
    items: list[int]
    inner: Shelf | None

    def __init__(self) -> None:
        self.items = [1, 2, 3]
        self.inner = None

    @property
    def same(self) -> Shelf:
        return self




SEVEN: Final = 7
YES: Final = True
WIDE: Final[int] = True
RATIO: Final[float] = 3
SUM: Final = SEVEN + 1 - 3 * 2
BITS: Final = (SEVEN | 8) & ~1 ^ 3
SHIFTED: Final = (1 << 40) >> 38
POWER: Final = (SEVEN - 5) ** (1 + 2) ** 2
ODD_POWER: Final = (-3) ** 5
ZERO_POWER: Final = 0 ** 0
BIG_POWER: Final = 10 ** 18
LONG_POWER: Final = 1 ** (1 << 62)
BOOL_SHIFT: Final = YES << 40
BOOL_SUM: Final = YES + YES
BOOL_MINUS: Final = -YES
BOOL_PLUS: Final = +YES
BOOL_INVERT: Final = ~YES
BOOL_AND: Final = YES & (not YES)
BOOL_XOR: Final = YES ^ 2
INT_FROM_BOOL: Final = WIDE << 33
FLOATS: Final = 1.5 * RATIO - YES + 0.25
FLOAT_MINUS: Final = -RATIO
FLOAT_PLUS: Final = +2.5
NOT_FLOAT: Final = not 0.0
PAST_WIDTH: Final = 1 >> 70
MINUS_PAST_WIDTH: Final = -1 >> 70
INVERSE: Final = 2 ** -1
FLOAT_POWER: Final = 2.0 ** 3
FLOORED: Final = SEVEN // -2
HALVED: Final = 2 ** (SEVEN // 2)
CHOSEN: Final = 5 if SEVEN > 2 else 3
CALLED: Final = one() + 1
CALLED_BY_NOT: Final = not one()
TEXT: Final = "a" + "b"
INFINITE: Final = 1e308 * 10
MAYBE: Final[int | None] = 3
PAIR: Final[tuple[int, float]] = (SEVEN, 2 ** 3)
NESTED: Final[tuple[tuple[int, int], bool]] = ((1, SUM), True)
WITH_CALL: Final[tuple[int, int]] = (one(), 1)
SAME: Final[tuple[int, int]] = WITH_CALL
WITH_NONE: Final[tuple[int | None, int]] = (None, 1)
WITH_ENUM: Final[tuple[Kind, int]] = (Kind.Value, 1)
WITH_TEXT: Final[tuple[str, int]] = ("a", 1)
EMPTY: Final[tuple[()]] = ()
MAYBE_PAIR: Final[tuple[int, int] | None] = (2, 1)
LENGTHS: Final = len(WITH_CALL) * 10 + len(WITH_TEXT)
NO_LENGTH: Final = len("abc")
LEAST: Final = -9223372036854775808
COUNTER: int = 6
FROM_VARIABLE: Final = COUNTER + 1
MIXED: Final = SEVEN * 1.5 + 1
MIXED_BOOL: Final = 7 + YES
THINGS: Final = [1, 2]
OF_LIST: Final = len(THINGS)
OF_CLASS: Final = len(Kind)
SHELF: Final = Shelf()
OF_FIELD: Final = len(SHELF.items)
OF_INNER_FIELD: Final = len(SHELF.same.items)
WITH_OBJECT: Final[tuple[object, int]] = (1, 2)
declared: int
_LIBCPP_mine: int = 1
MAC_OS_mine: int = 2
_GLIBCXX_mine: int = 3
__glibcxx_mine: int = 4
__libcpp_mine: int = 5


def test_scalars() -> None:
    assert [SUM, BITS, SHIFTED, POWER, ODD_POWER, ZERO_POWER, BIG_POWER, LONG_POWER] == (
        [2, 13, 4, 512, -243, 1, 1000000000000000000, 1])
    assert [BOOL_SHIFT, BOOL_SUM, BOOL_MINUS, BOOL_PLUS, BOOL_INVERT, BOOL_XOR, INT_FROM_BOOL] == (
        [1099511627776, 2, -1, 1, -2, 3, 8589934592])
    assert f"{LEAST} {FROM_VARIABLE} {MIXED} {MIXED_BOOL}" == '-9223372036854775808 7 11.5 8'
    assert f"{BOOL_AND} {NOT_FLOAT} {FLOATS} {FLOAT_PLUS}" == 'False True 3.75 2.5'
    assert FLOAT_MINUS == -3 and WIDE == 1


def test_import_time() -> None:
    assert [PAST_WIDTH, MINUS_PAST_WIDTH, FLOORED, HALVED, CHOSEN, CALLED] == [0, -1, -4, 8, 5, 2]
    assert f"{INVERSE} {FLOAT_POWER} {CALLED_BY_NOT} {TEXT} {INFINITE} {MAYBE}" == '0.5 8.0 False ab inf 3'


def test_tuples() -> None:
    assert f"{NESTED} {WITH_CALL} {SAME} {WITH_NONE} {WITH_TEXT} {EMPTY} {MAYBE_PAIR}" == (
        "((1, 2), True) (1, 1) (1, 1) (None, 1) ('a', 1) () (2, 1)")
    assert [OF_LIST, OF_CLASS, OF_FIELD, OF_INNER_FIELD, WITH_OBJECT[1]] == [2, 2, 3, 3, 2]
    assert [LENGTHS, NO_LENGTH, len(EMPTY), len(PAIR)] == [22, 3, 0, 2]
    assert PAIR == (7, 8)
    assert WITH_ENUM[0] is Kind.Value and WITH_ENUM[0].value == 1


def test_names() -> None:
    assert [_LIBCPP_mine, MAC_OS_mine, _GLIBCXX_mine, __glibcxx_mine, __libcpp_mine] == [1, 2, 3, 4, 5]
    assert f"{Kind.Value} {Kind.Value.value} {Kind.Other}" == 'Kind.Value 1 Kind.Other'


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_scalars, test_scalars.__name__)
    registry.add_test_method(test_import_time, test_import_time.__name__)
    registry.add_test_method(test_tuples, test_tuples.__name__)
    registry.add_test_method(test_names, test_names.__name__)

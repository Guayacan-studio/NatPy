# natpy-test: kind=case expect=run
# summary: operators between types that differ: an IntEnum as an int, containers of ints beside containers of floats, a tuple
#   beside a `tuple[T, ...]`, and a `%` whose operand the format does not read
# exercises: 03-semantics/operators-dunders.md, 02-runtime-library/strings.md
from __future__ import annotations

from enum import Enum, IntEnum

from test_registry import ITestRegistry


class Bit(IntEnum):
    LOW = 1
    HIGH = 3


class Color(Enum):
    RED = 1
    BLUE = 2


def shift(b: Bit, n: int) -> str:
    try:
        return f"{b << n} {b >> n}"
    except ValueError as e:
        return str(e)


def test_enum_arithmetic() -> None:
    print(shift(Bit.HIGH, 2), shift(Bit.HIGH, -2), Bit.LOW << Bit.HIGH, (Bit.HIGH << 70) & 0xFF)
    print(Bit.HIGH + 1, Bit.HIGH * Bit.HIGH, 2 - Bit.HIGH, Bit.HIGH // 2, Bit.HIGH % 2, -Bit.HIGH, Bit.HIGH ** 2)


def test_identity() -> None:
    x: object = True
    c: Color | None = Color.RED
    b = len("ab") == 2
    print(x is True, x is not None, c is Color.RED, c is not Color.BLUE, b is True, b is not False)


def test_containers_of_other_numbers() -> None:
    f, i, d = [1.0], [1], {1: 2}
    print(f == d, f != d, f == {1}, i == d, i == {1}, i == f, {1} == {1.0}, {1: 1} == {1: 1.0}, b"ab" == f, tuple(i) == f)


def joined(v: tuple[int | None, ...], o: tuple[object, ...]) -> str:
    v += (None, 4)
    v = (None,) + v + (None,) + (3,) + ()
    o += (1, "a")
    return str(v) + str(o + (1, "b"))


def test_tuple_sums() -> None:
    print(joined((1, None), (2,)))
    pair = (1, 2)
    v = tuple([1.5])
    print(len(v + pair), len(pair + v))


def test_percent_operands() -> None:
    print("ab" % [1, 2], "ab" % range(3), "ab" % b"x", b"ab" % [1], b"ab" % {1: 2}, "%s" % [1, 2])
    print("ab" % {1: 2}, "%s" % {1: 2}, "%(a)s %(b)d" % {"a": "x", "b": 3})
    mixed: dict[object, int] = {"a": 1, 2: 3}
    print("%(a)d" % mixed)
    for operand in ({1: 2}, {3: 4}):
        try:
            print("%(a)s" % operand)
        except (KeyError, TypeError) as e:
            print("no key")
    try:
        print("ab" % tuple([1]))
    except TypeError as e:
        print(e)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_enum_arithmetic, test_enum_arithmetic.__name__)
    registry.add_test_method(test_identity, test_identity.__name__)
    registry.add_test_method(test_containers_of_other_numbers, test_containers_of_other_numbers.__name__)
    registry.add_test_method(test_tuple_sums, test_tuple_sums.__name__)
    registry.add_test_method(test_percent_operands, test_percent_operands.__name__)

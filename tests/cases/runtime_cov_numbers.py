# natpy-test: kind=case expect=run
# summary: the edges of the numeric runtime -- 64-bit limits, ZeroDivisionError and ValueError of every operator, rounding
#   to digits, pow with a modulus, int() of text in a base, numbers held as objects, affine subscripts out of range
# exercises: 03-semantics/operators-dunders.md, 05-stdlib/builtins.md

from __future__ import annotations
from typing import Callable
from test_registry import ITestRegistry

_NAN: float = float("nan")
_INF: float = float("inf")
_MIN: int = -0x7FFFFFFFFFFFFFFF - 1
_MAX: int = 0x7FFFFFFFFFFFFFFF


def _show(run: Callable[[], object]) -> str:
    try:
        return repr(run())
    except ZeroDivisionError as e:
        return "ZeroDivisionError"
    except ValueError as e:
        return "ValueError"
    except OverflowError as e:
        return "OverflowError"
    except IndexError as e:
        return "IndexError: " + str(e)


def _ints(op: str, a: int, b: int) -> str:
    if op == "//":
        return _show(lambda: a // b)
    if op == "%":
        return _show(lambda: a % b)
    if op == "**":
        return _show(lambda: a ** b)
    return _show(lambda: a / b)


def _floats(op: str, a: float, b: float) -> str:
    if op == "//":
        return _show(lambda: a // b)
    if op == "%":
        return _show(lambda: a % b)
    if op == "**":
        return _show(lambda: a ** b)
    return _show(lambda: divmod(a, b))


def _pow(a: int, b: int, m: int) -> str:
    return _show(lambda: pow(a, b, m))


def _digits(x: float, n: int) -> str:
    return _show(lambda: round(x, n))


def _nearest(x: float) -> str:
    return _show(lambda: round(x))


def _toward_zero(x: float) -> str:
    return _show(lambda: int(x))


def _int_of(t: str, base: int) -> str:
    return _show(lambda: int(t, base))


def _int_of_text(t: str) -> str:
    return _show(lambda: int(t))


def _float_of(t: str) -> str:
    return _show(lambda: float(t))


def _large_int(t: str, base: int) -> bool:
    """Outside the 64 bits: an OverflowError, or CPython's large int."""
    try:
        n: int = int(t, base)
        return n > _MAX or n < _MIN
    except OverflowError:
        return True


def _large_power(base: int, exp: int) -> bool:
    try:
        n: int = base ** exp
        return n > _MAX or n < _MIN
    except OverflowError:
        return True


def test_integer_division() -> None:
    values: list[int] = [7, -7, 1, -1, 2, _MIN, _MAX, 0]
    for a in values:
        print(a, [_ints("//", a, b) for b in values if not (a == _MIN and b == -1)],
              [_ints("%", a, b) for b in values], [_ints("/", a, b) for b in values])
    try:
        print(_MIN // values[3] == 2 ** 62 * 2)
    except OverflowError:
        print(True)


def test_float_operators() -> None:
    values: list[float] = [1.5, -1.5, 0.0, -0.0, 2.0, 0.5, _INF, -_INF, _NAN]
    for a in values:
        print(a, [_floats("//", a, b) for b in values], [_floats("%", a, b) for b in values],
              [_floats("divmod", a, b) for b in values])


def test_powers() -> None:
    bases: list[float] = [2.0, 0.0, -0.0, 1.0, -1.0, 0.5, 1e200, _INF, -_INF, _NAN]
    for a in bases:
        print(a, [_floats("**", a, b) for b in [2.0, -1.0, 0.0, 3.0, _INF, -_INF, _NAN]])
    print([_ints("**", a, b) for a in [0, 1, -1, 2, -2, 3, 10] for b in [0, 1, 2, 5, 18]])
    print(2 ** 62, (-2) ** 63, 3 ** 39, 0 ** 0)
    for base, exp in [(3, 40), (10, 19), (_MAX, 2), (_MIN, 3)]:
        print(_large_power(base, exp))
    print([_pow(a, b, m) for a in [0, 3, -3, 6, _MIN, _MAX] for b in [0, 1, 5, -1, 62] for m in [7, -7, 1, 9, 0, _MAX]])


def test_rounding() -> None:
    print([round(x) for x in [0.5, 1.5, 2.5, -0.5, -1.5, 0.49999999999999994, 1e18, 2.0 ** 62]])
    print([_nearest(x) for x in [_NAN, _INF, -_INF]], [round(b) for b in [True, False]])
    print([_toward_zero(x) for x in [_NAN, _INF, 1.9, -1.9, -9223372036854775808.0]])
    for n in [2, 0, -1, -2, -3, 17, 22, 323, 400, -308, -400]:
        print(n, [_digits(x, n) for x in [1234.5678, -1234.5678, 15.0, 25.0, 0.0, -0.0, _NAN, _INF, 2.675, 5e-324]])
    for n in [3, 0, -1, -2, -17, -18, -19, -40]:
        print(n, [round(x, n) for x in [15, 25, 26, -15, -26, 14, 1250, 0, 10 ** 18, 6]])
    print(_show(lambda: round(1.7976931348623157e308, -308)))


def test_text_to_int() -> None:
    texts: list[str] = ["12", "+12", "-12", " 12 ", "1_000", "1__0", "_1", "1_", "", " ", "+", "-", "0x1f", "0X1F", "0b101", "0o17", "0x", "012",
                        "00", "z", "Z", "aZ", "1f", "1F", "\u0663", "1.0", "@", "[", "{", "/", ":"]
    for base in [10, 0, 16, 2, 8, 36]:
        print(base, [_int_of(t, base) for t in texts])
    print([_int_of_text(t) for t in texts], _show(lambda: int("1", 1)), _show(lambda: int("1", 37)))
    print(int("9223372036854775807") == _MAX, int("-9223372036854775808", 0) == _MIN, int("-8000000000000000", 16) == _MIN)
    for t in ["9223372036854775808", "-9223372036854775809", "99999999999999999999999"]:
        for base in [10, 16, 0]:
            print(_large_int(t, base))
    try:
        print(int("9223372036854775808") > _MAX)
    except OverflowError:
        print(True)


def test_text_to_float() -> None:
    for t in ["1.5", "+1.5", " -1.5e3 ", "1_0.5", "1_.5", "1._5", "1e_5", "1e5_0", "_1.0", "1.0_", "nan", "-inf", "+Infinity", "infinit", "1e400",
              "-1e400", "1e-400", ".5", "5.", ".", "", "1e", "0x1p3", "1_e5", "1__0.0", "\u0661.5"]:
        print(repr(t), _float_of(t))
    print([repr(x) for x in [1e16, 1e15, 123456789012345680.0, 1e-4, 1e-5, 1.5e300, 100.0, 5e-324, -0.0, _NAN, _INF, -_INF, 1e22, 1.25e-7]])


def test_affine_subscripts() -> None:
    items: list[int] = [i * i for i in range(12)]
    data: bytes = bytes(range(48))

    def total(first: int, last: int, scale: int, shift: int) -> int:
        out: int = 0
        for i in range(first, last):
            out += items[i * scale + shift] + data[i * scale - shift]
        return out

    print(total(0, 3, 4, 0), total(1, 4, 3, -1), total(0, 0, 1, 0), total(1, 3, -1, 5), total(-3, -1, -2, 1))
    print(_show(lambda: total(0, 4, 4, 0)), _show(lambda: total(0, 2, 1, 40)), _show(lambda: total(5, 30, 1, 0)))
    for bad in [(1, 3, 2 ** 62, 5), (-3, -1, 2 ** 62, 5), (1, 3, -(2 ** 62), -5), (2, 4, 1, _MAX - 1)]:
        print(_large(items, bad[0], bad[1], bad[2], bad[3]))


def _large(items: list[int], first: int, last: int, scale: int, shift: int) -> str:
    try:
        out: int = 0
        for i in range(first, last):
            out += items[i * scale + shift]
        return str(out)
    except IndexError:
        return "IndexError"


def test_numbers_as_objects() -> None:
    values: list[object] = [1, True, False, 2.5, 1e300, _NAN, -1, 2 ** 62, "x"]
    for v in values:
        print(type(v).__name__, str(v), repr(v), bool(v), isinstance(v, int), isinstance(v, float), isinstance(v, bool), isinstance(v, str), f"{v}")
    print([hash(x) == hash(y) for x, y in [(1.0, 1), (2.0 ** 61, 2 ** 61), (-1.0, -1), (0.0, 0), (1.0, True)]], hash(1e300) == hash(1e300), hash(-1e300) == hash(-1e300))


def _in_base(text: str, base: int) -> str:
    return _show(lambda: int(text, base))


def _formatted(v: object, spec: str) -> str:
    return _show(lambda: format(v, spec))


def test_edges_of_parsing_and_formatting() -> None:
    print(_pow(-4, 1, 2), _pow(-4, 3, 4), _pow(-4, 3, -4))
    for text in ["99999999999999999999x", "1 2", "0x", "0b_", "0b_1"]:
        print(_in_base(text, 10), _in_base(text, 0), _in_base(text, 2))
        try:
            print(int(text))
        except ValueError as e:
            print(e)
    for spec in [",,", "_,", ",_", "#", "#.3", "f", "%", "g"]:
        print(spec, _formatted(12, spec), _formatted(12.0, spec), _formatted(-_NAN, spec))
    print(format(1e20, "#"), format(0.0, "#"))
    print("%03d|%03d|%06.1f|%03x" % (7, -12345, 2.25, 0xABCD))
    print(1, 2, "x", sep="")
    print(1, 2.5, sep="", end="|\n")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_integer_division, test_integer_division.__name__)
    registry.add_test_method(test_float_operators, test_float_operators.__name__)
    registry.add_test_method(test_powers, test_powers.__name__)
    registry.add_test_method(test_rounding, test_rounding.__name__)
    registry.add_test_method(test_text_to_int, test_text_to_int.__name__)
    registry.add_test_method(test_text_to_float, test_text_to_float.__name__)
    registry.add_test_method(test_affine_subscripts, test_affine_subscripts.__name__)
    registry.add_test_method(test_numbers_as_objects, test_numbers_as_objects.__name__)
    registry.add_test_method(test_edges_of_parsing_and_formatting, test_edges_of_parsing_and_formatting.__name__)

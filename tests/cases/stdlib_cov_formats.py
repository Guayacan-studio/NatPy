# natpy-test: kind=case expect=run
# summary: the format mini-language and printf-style formatting over every type character, flag and size, for ints,
#   floats that are not finite, strings, None, tuples, classes and other objects, with each error text
# exercises: 02-runtime-library/strings.md §8

from __future__ import annotations
import math
from typing import Callable
from test_registry import ITestRegistry


class _Plain:
    """Has no __format__, __str__ or __repr__ of its own."""


class _Shown:
    def __str__(self) -> str:
        return "shown"

    def __repr__(self) -> str:
        return "<shown>"


def _outcome(run: Callable[[], str]) -> str:
    try:
        return repr(run())
    except ValueError as e:
        return "ValueError: " + str(e)
    except OverflowError as e:
        return "OverflowError: " + str(e)
    except TypeError as e:
        return "TypeError: " + str(e)
    except KeyError as e:
        return "KeyError: " + str(e)


def _shown(value: object | None, spec: str) -> str:
    return _outcome(lambda: format(value, spec))


_SPECS: list[str] = [
    "", "-", "+", " ", "z", "#", "08", "<08", "^9", "=+9", "*=9", "x<3", "0=9", ",", "_", ",_", "_,", ".3", ".0", ",.2f", "_.2f",
    ".2,f", ".2_f", ".4_,f", ".6,", ".6_e", "#.0f", "#.0e", "#.3g", "#.9g", "#.0g", ".0g", ".0e", "zf", "z.1f", "+.1%", "n", "e", "E", "f",
    "F", "g", "G", "%", "d", "b", "o", "x", "X", "c", "s", "#b", "#o", "#x", "#X", "_b", "_o", "_x", "_X", "#_X", ",x", ",g", ",e",
    ",E", ",G", ",F", ",%", "012,", "012,.1f", "09_x", "+c", "#c", "zd", "zs", "#s", "=5s", "+s", ".2s", ".9s", "5s", "^7s", "05s", "q",
    "99999999999999999999d", ".99999999999999999999f", ".", "5 ", "\u00e9>5", "0>+7.1f", "F>8", "10n",
]


def test_ints() -> None:
    for value in (0, 7, -255, 1234567, 65, 0x110000, 171):
        for spec in _SPECS:
            print(value, spec, _shown(value, spec))


def test_floats() -> None:
    for value in (0.0, -0.0, 1.5, -1234567.891, 1e300, 1.5e-7, 100000.0, 123456789012345680.0, math.inf, -math.inf, math.nan, -0.04, 1.0):
        for spec in _SPECS:
            print(value, spec, _shown(value, spec))


def test_other_values() -> None:
    plain: object = _Plain()
    for spec in _SPECS:
        print(spec, _shown("caf\u00e9", spec), _shown(None, spec), _shown(True, spec), _shown((1, 2), spec), _shown(_Shown(), spec))
    assert _shown(plain, ">3").startswith("TypeError: unsupported format string passed to _Plain.__format__")
    assert format(int) == "<class 'int'>" and _outcome(lambda: format(int, ">20")).startswith("TypeError: unsupported format string")
    none: str | None = None
    missing: _Shown | None = None
    assert f"{none}{missing}" == "NoneNone" and _outcome(lambda: f"{missing:>5}").startswith("TypeError: unsupported format")
    assert _outcome(lambda: f"{none:>5}").startswith("TypeError: unsupported format string passed to NoneType")
    pair: tuple[int, int] = (1, 2)
    assert f"{pair}" == "(1, 2)" and _outcome(lambda: f"{pair:>9}").startswith("TypeError: unsupported format string passed to tuple")


def _percent(fmt: str, value: object | None) -> str:
    return _outcome(lambda: fmt % value)


def test_percent() -> None:
    flags: list[str] = ["", "-0", "+0", " #", "0"]
    sizes: list[str] = ["", "9", ".0", "12.4", "hL"]
    values: list[object | None] = [0, -255, 171, 2.75, -1e18, math.nan, math.inf, "caf\u00e9", True, False, None, _Shown(), 0x110000, "z"]
    for kind in "diuxXoeEfFgGcrsa%zb":
        for flag in flags:
            for size in sizes:
                fmt: str = "%" + flag + size + kind
                print(fmt, *[_percent(fmt, v) for v in values], sep="|")


def test_percent_arguments() -> None:
    a: int = 5
    print(_outcome(lambda: "%*d|%-*d" % (6, a, 6, a)), _outcome(lambda: "%*d" % (-6, a)), _outcome(lambda: "%.*f" % (-1, 2.5)))
    print(_outcome(lambda: "%.*f" % (2, 2.5)), _outcome(lambda: "%*d" % ("x", a)), _outcome(lambda: "%.*f" % ("x", 2.5)))
    print(_outcome(lambda: "%%|%d" % a), _outcome(lambda: "%5%|%d" % a), _outcome(lambda: "%d %-3%" % a))
    d: dict[str, object] = {"a": 1, "(b)": 2, "": 3}
    print(_outcome(lambda: "%(a)d %((b))d %()d %(a)%" % d), _outcome(lambda: "%(a" % d), _outcome(lambda: "%(a)" % d))
    print(_outcome(lambda: "%(zz)d" % d), _outcome(lambda: "%(a)d %d" % d), _outcome(lambda: "%(a)d" % a))
    for fmt in ("%", "%5", "%.", "%.5", "%l", "%d %d", "none", "%d %"):
        print(fmt, _percent(fmt, 3))
    held: object = (1, "x")
    print("%d-%s" % held, "%s" % int, "%r" % (str,), "%s %r" % (_Shown(), _Shown()))
    assert "%s" % _Plain() != "" and "%a" % "\u20ac\U0001f600\xe9" == "'\\u20ac\\U0001f600\\xe9'"


def test_bytes_percent() -> None:
    data: bytes = b"ab\xff"
    for fmt in (b"%s", b"%b", b"%.1s", b"%.9b", b"%5b", b"%-5b|", b"%r", b"%a", b"%.2a", b"%d", b"%c", b"%z", b"%%"):
        print(fmt, _bytes(fmt, data), _bytes(fmt, 65), _bytes(fmt, 300), _bytes(fmt, "s"), _bytes(fmt, b"q"), _bytes(fmt, None))


def _bytes(fmt: bytes, value: object | None) -> str:
    return _outcome(lambda: repr(fmt % value))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_ints, test_ints.__name__)
    registry.add_test_method(test_floats, test_floats.__name__)
    registry.add_test_method(test_other_values, test_other_values.__name__)
    registry.add_test_method(test_percent, test_percent.__name__)
    registry.add_test_method(test_percent_arguments, test_percent_arguments.__name__)
    registry.add_test_method(test_bytes_percent, test_bytes_percent.__name__)

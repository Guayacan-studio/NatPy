# natpy-test: kind=case expect=run
# summary: printf-style `str % args` -- every conversion (s r a d i u x X o e E f F g G c %),
#   flags (- + space # 0), width/precision incl. `*`, `%(key)` mapping lookups, a tuple display vs
#   a tuple value vs a single value vs an object-typed operand recovered at runtime, `%=`, and
#   CPython's exact TypeError/ValueError/OverflowError messages.
from __future__ import annotations
from test_registry import ITestRegistry


def err(fmt: str, v: object | None) -> str:
    try:
        return fmt % v
    except TypeError as e:
        return "TypeError: " + str(e)
    except ValueError as e:
        return "ValueError: " + str(e)
    except OverflowError as e:
        return "OverflowError: " + str(e)
    except KeyError as e:
        return "KeyError: " + str(e)


def test_string_conversions() -> None:
    assert "%s|%r|%a" % ("x", "y", "é") == "x|'y'|'\\xe9'"
    assert "%5s|%-5s|%.2s|%05s" % ("ab", "ab", "abc", "ab") == "   ab|ab   |ab|   ab"
    assert "%-8.3s|%.2s" % ("abcdef", None) == "abc     |No"
    assert "%s %s" % ((1, 2), 3) == "(1, 2) 3"
    assert "%c%c%3c|" % (65, "b", 65) == "Ab  A|"
    assert "%%|%s|%d%%" % (1, 5) == "%|1|5%"


def test_integer_conversions() -> None:
    assert "%d %i %u" % (3.7, True, -2) == "3 1 -2"
    assert "%05d|%-5d|%+d|% d|%.3d|%5.3d|%05.3d|%-05d" % (42, 42, 42, 42, 5, 5, 5, 5) == (
        "00042|42   |+42| 42|005|  005|00005|5    "
    )
    assert "%x %X %#x %o %#o %#06x %.3x %+x %#.3o" % (255, 255, 255, 8, 8, 255, 10, 10, 8) == (
        "ff FF 0xff 10 0o10 0x00ff 00a +a 0o010"
    )
    assert "%x|%#X|%ld %hd|%-+6d|" % (-255, 255, 1, 2, 3) == "-ff|0XFF|1 2|+3    |"


def test_float_conversions() -> None:
    assert "%f %.2f %e %.3E" % (1.5, 2.345, 1234.5, 1234.5) == "1.500000 2.35 1.234500e+03 1.234E+03"
    assert "%g %G %#g % 05.1f" % (0.0001, 1e20, 1.5, 2.5) == "0.0001 1E+20 1.50000  02.5"
    assert "%10.4f|%-10.1e|%.0f %.0f|%f" % (3.14159, 31415.9, 0.5, 1.5, True) == "    3.1416|3.1e+04   |0 2|1.000000"
    assert "%*d|%-*.*f" % (5, 42, 8, 2, 3.14159) == "   42|3.14    "


def test_operand_shapes() -> None:
    d: dict[str, int] = {"a": 1, "b": 2}
    assert "%(a)s-%(b)05d" % d == "1-00002"
    one: dict[str, int] = {"a": 1}
    assert "%s %(a)s" % one == "{'a': 1} 1"
    xs: list[int] = [1, 2]
    assert "%s" % xs == "[1, 2]"
    t: tuple[int, str] = (7, "q")
    assert "%d-%s" % t == "7-q"
    assert "hi" % d == "hi"
    maybe: int | None = None
    assert "%s|%s" % (maybe, None) == "None|None"
    o: object = (1, "z")
    m: object = {"k": 5}
    assert "%d/%s" % o == "1/z"
    assert "%(k)03d" % m + "|" + "%s" % m == "005|{'k': 5}"
    assert err("%(k)03d|%s", m) == "TypeError: not enough arguments for format string"
    s: str = "v=%d"
    s %= 9
    assert s == "v=9"


def test_errors() -> None:
    assert err("%s %s", 1) == "TypeError: not enough arguments for format string"
    assert err("%s", (1, 2)) == "TypeError: not all arguments converted during string formatting"
    assert err("hi", 1) == "TypeError: not all arguments converted during string formatting"
    assert err("%d", "x") == "TypeError: %d format: a real number is required, not str"
    assert err("%d", None) == "TypeError: %d format: a real number is required, not NoneType"
    assert err("%x", 1.5) == "TypeError: %x format: an integer is required, not float"
    assert err("%f", "x") == "TypeError: must be real number, not str"
    assert err("%", 1) == "ValueError: incomplete format"
    assert err("%z", 1) == "ValueError: unsupported format character 'z' (0x7a) at index 1"
    assert err("%.2z", 1) == "ValueError: unsupported format character 'z' (0x7a) at index 3"
    assert err("%(a)s", 1) == "TypeError: format requires a mapping"
    assert err("%c", "ab") == "TypeError: %c requires an int or a unicode character, not a string of length 2"
    assert err("%c", -1) == "OverflowError: %c arg not in range(0x110000)"
    assert err("%*d", ("x", 1)) == "TypeError: * wants int"
    missing: dict[str, int] = {}
    assert err("%(a)s", missing) == "KeyError: 'a'"


class _PctBase:
    pass


class _PctNamed(_PctBase):
    def __str__(self) -> str:
        return "named"

    def __repr__(self) -> str:
        return "Named()"


def test_operand_dispatch() -> None:
    b: _PctBase = _PctNamed()
    assert "%s|%r" % (b, b) == "named|Named()"
    assert "%s %r %s %r %s" % (True, False, 2.5, 1e16, -7) == "True False 2.5 1e+16 -7"
    xs: list[object] = [1, "a", 2.5, True]
    assert "%s %s %s %s" % (xs[0], xs[1], xs[2], xs[3]) == "1 a 2.5 True"
    assert "%r|%d|%r" % (xs[1], xs[3], xs[2]) == "'a'|1|2.5"
    d = {"k": _PctNamed()}
    assert "%(k)s/%(k)r" % d == "named/Named()"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_string_conversions, test_string_conversions.__name__)
    registry.add_test_method(test_integer_conversions, test_integer_conversions.__name__)
    registry.add_test_method(test_float_conversions, test_float_conversions.__name__)
    registry.add_test_method(test_operand_shapes, test_operand_shapes.__name__)
    registry.add_test_method(test_errors, test_errors.__name__)
    registry.add_test_method(test_operand_dispatch, test_operand_dispatch.__name__)

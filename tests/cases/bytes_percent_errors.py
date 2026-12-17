# natpy-test: kind=case expect=run
# summary: bytes % formatting -- width/precision on %b, %c forms, None/int operands, object-typed and boxed-tuple right-hand sides, %= on bytes and bytearray, and the exact TypeError/ValueError/OverflowError texts of every rejection
# exercises: 02-runtime-library/strings.md §8, 05-stdlib/builtins.md

from __future__ import annotations

from typing import Callable

from test_registry import ITestRegistry


def outcome(f: Callable[[], object]) -> str:
    try:
        f()
    except Exception as e:
        return type(e).__name__ + ": " + str(e)
    return "no error"


def test_width_precision_and_c() -> None:
    assert b"%5b|%-5b|%.2b|%5.1b" % (b"ab", b"cd", b"xyz", b"pq") == b"   ab|cd   |xy|    p"
    assert b"%s%s" % (b"a", b"b") == b"ab"
    assert b"%c%c" % (65, b"z") == b"Az"
    assert b"%3c|%-3c|" % (66, 67) == b"  B|C  |"
    assert b"%c" % 0 == b"\x00" and b"%c" % 255 == b"\xff"
    assert b"%d%%" % 5 == b"5%"
    assert b"%r|%a" % (b"x", b"y") == b"b'x'|b'y'"
    assert b"%b" % b"" == b""
    assert b"%b" % bytearray(b"ba") == b"ba"


def test_rhs_shapes() -> None:
    o: object = b"x"
    assert b"[%b]" % o == b"[x]"
    t: object = (b"a", 7)
    assert b"%b:%d" % t == b"a:7"
    e: object = ()
    assert b"none" % e == b"none"
    single: tuple[bytes] = (b"k",)
    assert b"%b" % single == b"k"
    assert b"%b" % (b"k",) == b"k"


def test_rejections() -> None:
    assert outcome(lambda: b"%b" % "s") == (
        "TypeError: %b requires a bytes-like object, or an object that implements __bytes__, not 'str'")
    assert outcome(lambda: b"%b" % 5) == (
        "TypeError: %b requires a bytes-like object, or an object that implements __bytes__, not 'int'")
    assert outcome(lambda: b"%s" % None) == (
        "TypeError: %b requires a bytes-like object, or an object that implements __bytes__, not 'NoneType'")
    assert outcome(lambda: b"%c" % b"ab") == (
        "TypeError: %c requires an integer in range(256) or a single byte, not a bytes object of length 2")
    assert outcome(lambda: b"%c" % bytearray(b"")) == (
        "TypeError: %c requires an integer in range(256) or a single byte, not a bytearray object of length 0")
    assert outcome(lambda: b"%c" % "s") == "TypeError: %c requires an integer in range(256) or a single byte, not str"
    assert outcome(lambda: b"%c" % 1.5) == "TypeError: %c requires an integer in range(256) or a single byte, not float"
    assert outcome(lambda: b"%c" % -1) == "OverflowError: %c arg not in range(256)"
    assert outcome(lambda: b"%c" % 256) == "OverflowError: %c arg not in range(256)"
    assert outcome(lambda: b"%" % ()) == "ValueError: incomplete format"
    assert outcome(lambda: b"%y" % 1) == "ValueError: unsupported format character 'y' (0x79) at index 1"
    assert outcome(lambda: b"%d" % (1, 2)) == "TypeError: not all arguments converted during bytes formatting"
    assert outcome(lambda: b"no fields" % 1) == "TypeError: not all arguments converted during bytes formatting"
    assert outcome(lambda: b"%d %d" % (1,)) == "TypeError: not enough arguments for format string"
    assert outcome(lambda: b"%d" % b"x") == "TypeError: %d format: a real number is required, not bytes"
    assert outcome(lambda: "%b" % b"x") == "ValueError: unsupported format character 'b' (0x62) at index 1"


def test_inplace_modulo() -> None:
    b: bytes = b"%d-%d"
    b %= (1, 2)
    assert b == b"1-2"
    ba: bytearray = bytearray(b"x=%d")
    ba %= 9
    assert ba == bytearray(b"x=9")
    assert isinstance(ba % (), bytearray)
    alias: bytearray = ba
    alias %= ()
    assert ba == bytearray(b"x=9")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_width_precision_and_c, test_width_precision_and_c.__name__)
    registry.add_test_method(test_rhs_shapes, test_rhs_shapes.__name__)
    registry.add_test_method(test_rejections, test_rejections.__name__)
    registry.add_test_method(test_inplace_modulo, test_inplace_modulo.__name__)

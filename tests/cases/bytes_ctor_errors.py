# natpy-test: kind=case expect=run
# summary: bytes()/bytearray() constructor rejections -- an encoding or errors argument without text, text without an encoding, an empty encoding name (a LookupError, not "absent"), bad encoding and handler names, negative and unallocatable sizes, out-of-range byte values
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


def test_encoding_without_text() -> None:
    assert outcome(lambda: bytes(5, "utf-8")) == "TypeError: encoding without a string argument"
    assert outcome(lambda: bytes(b"x", "utf-8")) == "TypeError: encoding without a string argument"
    assert outcome(lambda: bytes(bytearray(b"x"), "utf-8")) == "TypeError: encoding without a string argument"
    assert outcome(lambda: bytes([1], "utf-8")) == "TypeError: encoding without a string argument"
    assert outcome(lambda: bytes(3, "utf-8", "strict")) == "TypeError: encoding without a string argument"
    assert outcome(lambda: bytes(3, encoding="utf-8")) == "TypeError: encoding without a string argument"
    assert outcome(lambda: bytes(3, errors="strict")) == "TypeError: errors without a string argument"
    assert outcome(lambda: bytes(b"x", errors="strict")) == "TypeError: errors without a string argument"
    assert outcome(lambda: bytearray(2, "utf-8")) == "TypeError: encoding without a string argument"


def test_text_without_encoding() -> None:
    assert outcome(lambda: bytes("x")) == "TypeError: string argument without an encoding"
    assert outcome(lambda: bytes("x", errors="strict")) == "TypeError: string argument without an encoding"
    assert outcome(lambda: bytearray("x")) == "TypeError: string argument without an encoding"


def test_empty_encoding_is_not_absent() -> None:
    assert outcome(lambda: bytes("x", "")) == "LookupError: unknown encoding: "
    assert outcome(lambda: bytearray("x", "")) == "LookupError: unknown encoding: "
    assert outcome(lambda: bytes("x", encoding="")) == "LookupError: unknown encoding: "
    assert bytes("x", "utf-8") == b"x" and bytes("x", "utf-8", "strict") == b"x"


def test_bad_names_and_values() -> None:
    assert outcome(lambda: bytes("x", "klingon")) == "LookupError: unknown encoding: klingon"
    assert outcome(lambda: bytes("\xe9", "ascii", "bogus")) == "LookupError: unknown error handler name 'bogus'"
    assert bytes("x", "ascii", "bogus") == b"x"
    assert outcome(lambda: bytes([256])) == "ValueError: bytes must be in range(0, 256)"
    assert outcome(lambda: bytes([-1])) == "ValueError: bytes must be in range(0, 256)"
    assert outcome(lambda: bytearray([0, 300])) == "ValueError: byte must be in range(0, 256)"


def test_sizes() -> None:
    assert outcome(lambda: bytes(-1)) == "ValueError: negative count"
    assert outcome(lambda: bytearray(-1)) == "ValueError: negative count"
    assert outcome(lambda: bytes(2**62)) == "MemoryError: "
    assert outcome(lambda: bytearray(2**62)) == "MemoryError: "
    assert bytes(0) == b"" and bytes(3) == b"\x00\x00\x00" and len(bytearray(1000)) == 1000


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_encoding_without_text, test_encoding_without_text.__name__)
    registry.add_test_method(test_text_without_encoding, test_text_without_encoding.__name__)
    registry.add_test_method(test_empty_encoding_is_not_absent, test_empty_encoding_is_not_absent.__name__)
    registry.add_test_method(test_bad_names_and_values, test_bad_names_and_values.__name__)
    registry.add_test_method(test_sizes, test_sizes.__name__)

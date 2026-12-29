# natpy-test: kind=case expect=run
# summary: every bound of a slice in both directions, the final sigma rule after each ignorable character, casing at the
#   edges of the ASCII letters, identifiers, zlib's limits
# exercises: 02-runtime-library/collections.md, 02-runtime-library/strings.md, 05-stdlib/scope-triage.md

from __future__ import annotations
import zlib
from test_registry import ITestRegistry


def test_slices() -> None:
    items: list[int] = [0, 1, 2, 3, 4]
    text: str = "a\u00e9c\U0001f600e"
    data: bytes = b"01234"
    bounds: list[int | None] = [None, 0, 2, 4, 5, 9, -1, -5, -6, -99]
    for step in [1, 2, -1, -2, 9, -9, 0x7FFFFFFFFFFFFFFF, -0x7FFFFFFFFFFFFFFF, -0x7FFFFFFFFFFFFFFF - 1]:
        for start in bounds:
            print(step, start, [items[start:stop:step] for stop in bounds])
            assert all(["".join([text[i] for i in items[start:stop:step]]) == text[start:stop:step] for stop in bounds])
            assert all([bytes([48 + i for i in items[start:stop:step]]) == data[start:stop:step] for stop in bounds])
    empty: list[int] = []
    print(empty[::-1], empty[1:2], empty[-1:], ""[::-1], b""[::2])
    try:
        print(items[::len(empty)])
    except ValueError as e:
        print(e)


def test_final_sigma() -> None:
    for c in ["'", ".", ":", "^", "`", "-", " ", "", "\u0301", "\u00ad", "a", "1"]:
        print(ascii(("A\u03a3" + c).lower()), ascii(("A" + c + "\u03a3").lower()), ascii(("A\u03a3" + c + "B").lower()), ascii(("\u03a3" + c).lower()))


def test_casing_and_identifiers() -> None:
    edges: str = "@AZ[`az{\u00b5\u00df\u00ff\u0130\u0149\u01c4\u01c5\u1e9e\ufb01"
    print(ascii(edges.upper()), ascii(edges.lower()), ascii(edges.title()), ascii(edges.capitalize()), ascii(edges.swapcase()), ascii(edges.casefold()))
    names: list[str] = ["a", "_", "1", "a1", "a-", "", "\u00e9", "\u2118", "\u037a", "a\u00b7", "\u00b7", "\u0e33", "a\u0301", "\u0301", "\u1885"]
    print([n.isidentifier() for n in names], [n.isalpha() for n in names])


def test_zlib_limits() -> None:
    data: bytes = b"natpy " * 50
    print(zlib.adler32(b""), zlib.adler32(b"", 7), zlib.adler32(data), zlib.crc32(b""), zlib.crc32(data))
    for level in [-1, 0, 1, 9]:
        assert zlib.decompress(zlib.compress(data, level)) == data
    for bad in [-2, 10]:
        try:
            print(len(zlib.compress(data, bad)))
        except zlib.error:
            print("zlib.error")
    for bits in [5, -7, 16, -15]:
        try:
            print(bits, len(zlib.decompress(zlib.compress(data), bits)))
        except zlib.error:
            print(bits, "zlib.error")
    packed: bytes = zlib.compress(data)
    for broken in [packed[:-1], packed[:9], b"", b"x", packed[:4] + b"\xff\xff" + packed[6:], b"\x00" + packed]:
        try:
            print(len(zlib.decompress(broken)))
        except zlib.error:
            print("zlib.error")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_slices, test_slices.__name__)
    registry.add_test_method(test_final_sigma, test_final_sigma.__name__)
    registry.add_test_method(test_casing_and_identifiers, test_casing_and_identifiers.__name__)
    registry.add_test_method(test_zlib_limits, test_zlib_limits.__name__)

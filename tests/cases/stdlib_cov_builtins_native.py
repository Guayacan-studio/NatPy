# natpy-test: kind=native-only expect=run
# summary: what only NatPy does with the builtin types: a bytearray extended by itself (CPython raises BufferError) and
#   keyword arguments of update() for a mapping whose keys are not str, integers past 64 bits, bool() of None as a type argument, and attribute access in a str.format template known only at run time
# exercises: 02-runtime-library/collections.md, 02-runtime-library/strings.md

from __future__ import annotations
from collections import OrderedDict
from collections.abc import MutableMapping


def _refused(template: str) -> bool:
    try:
        template.format(1)
    except NotImplementedError:
        return True
    return False


def _truth[T](value: T) -> bool:
    return bool(value)


def _keywords_refused(m: MutableMapping[int, int] | dict[int, int] | OrderedDict[int, int]) -> bool:
    """A keyword is a `str` key, which such a mapping cannot hold; CPython stores it."""
    try:
        m.update(a=1)
    except TypeError:
        return True
    return False


def _fits(data: bytes, signed: bool) -> bool:
    try:
        int.from_bytes(data, "big", signed=signed)
    except OverflowError:
        return False
    return True


def __main__() -> int:
    b: bytearray = bytearray(b"ab")
    b += b
    assert b == b"abab"
    assert _refused("{0.x}") and _refused("{0[1]}")
    assert not _truth(None)
    numbers: dict[int, int] = {1: 2}
    ordered: OrderedDict[int, int] = OrderedDict([(1, 2)])
    general: MutableMapping[int, int] = numbers
    assert _keywords_refused(numbers) and _keywords_refused(ordered) and _keywords_refused(general)
    numbers.update({3: 4})
    ordered.update({3: 4})
    general.update({5: 6})
    assert not _fits(b"\x80" + b"\x00" * 7, False) and not _fits(b"\x01" + b"\x00" * 8, False)
    assert not _fits(b"\xff\x00" + b"\x00" * 7, True) and _fits(b"\x80" + b"\x00" * 7, True)
    return 0

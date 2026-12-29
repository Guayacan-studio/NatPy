# natpy-test: kind=native-only expect=run
# summary: zlib.compress/decompress limits that differ from CPython -- gzip wrappers (wbits 16..31) and the
#   auto-detect forms (32+) are `zlib.error` here, where CPython supports them
# exercises: runtime/python/natpy_stdlib/zlib.py

from __future__ import annotations
import zlib


def _raises_error(data: bytes, level: int, wbits: int) -> bool:
    try:
        zlib.compress(data, level, wbits)
    except zlib.error:
        return True
    return False


def _decompress_raises(data: bytes, wbits: int) -> bool:
    try:
        zlib.decompress(data, wbits)
    except zlib.error:
        return True
    return False


def __main__() -> int:
    assert _raises_error(b"abc", 6, 31)
    assert _raises_error(b"abc", 6, 16)
    assert _raises_error(b"abc", 6, 7)
    assert _raises_error(b"abc", 6, -16)
    assert not _raises_error(b"abc", 6, 9)
    assert not _raises_error(b"abc", 6, -9)
    packed: bytes = zlib.compress(b"abc")
    assert _decompress_raises(packed, 31)
    assert _decompress_raises(packed, 47)
    assert zlib.decompress(packed, 15) == b"abc"
    return 0

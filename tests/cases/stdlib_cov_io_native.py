# natpy-test: kind=native-only expect=run
# summary: io and zipfile where NatPy answers in its own way -- writing in the middle of text already read, the U mode,
#   standard input read from a file put in its place, closing the standard streams, and archives cut short
# exercises: 05-stdlib/modules.md's `io` and `zipfile` rows

from __future__ import annotations
import io
import os
import platform
import struct
import sys
import zipfile

_PATH: str = "stdlib_cov_io_native_" + str(os.getpid())


def _put(data: bytes) -> None:
    with io.FileIO(_PATH, "wb") as f:
        f.write(data)


def test_write_after_read() -> None:
    _put(b"abc\ndef\nghi")
    with io.open(_PATH, "r+") as t:
        assert t.readline() == "abc\n" and t.read(1) == "d" and t.tell() == 5
        assert t.write("XY") == 2
        t.flush()
        t.seek(0)
        assert t.read() == "abc\ndXY\nghi"
    with io.open(_PATH, "rU") as old:
        assert old.readline() == "abc\n"


def _bad(data: bytes) -> bool:
    _put(data)
    try:
        with zipfile.ZipFile(_PATH) as z:
            z.open("a")
    except zipfile.BadZipFile:
        return True
    return False


def test_short_archives() -> None:
    directory: bytes = struct.pack("<4s6H3L5H2L", b"PK\x01\x02", 20, 20, 0, 0, 0, 0, 0, 5000, 5000, 1, 0, 0, 0, 0, 0, 0) + b"a"
    local: bytes = struct.pack("<4s5H3L2H", b"PK\x03\x04", 20, 0, 0, 0, 0, 0, 50, 50, 1, 0) + b"a"

    def end(entries: int, at: int) -> bytes:
        return struct.pack("<4s4H2LH", b"PK\x05\x06", 0, 0, entries, entries, len(directory), at, 0)

    assert _bad(directory + end(2, 0))
    assert _bad(local + directory + end(1, len(local)))  # fewer bytes than the member's size
    beyond: bytes = directory[:42] + b"\xff\xff\x00\x00" + b"a"
    assert _bad(beyond + end(1, 0))


def test_standard_streams() -> None:
    _put(b"first\nsecond\n\xc3\xa9")
    os.close(0)
    assert os.open(_PATH, os.O_RDONLY) == 0
    raw: io._StdStream = io._StdStream(0)
    assert raw.read(3) == b"fir" and raw.read() == b"st\nsecond\n\xc3\xa9" and raw.read() == b""
    raw.seek(0)
    assert raw.tell() == 0 and raw.readable() and not raw.writable() and not raw.seekable() and raw.fileno() == 0
    raw.flush()
    refused: bool = False
    try:
        raw.truncate()
    except io.UnsupportedOperation:
        refused = True
    assert refused
    lines: list[str] = [line for line in sys.stdin]
    assert lines == ["first\n", "second\n", "\u00e9"] and sys.stdin.read() == ""
    sys.stdin.close()
    raw.close()
    raw.close()
    assert raw.closed and sys.stdin.closed
    sys.stderr.close()
    assert sys.stderr.closed


def __main__() -> int:
    test_write_after_read()
    test_short_archives()
    os.remove(_PATH)
    if platform.system() != "Windows":
        test_standard_streams()
        os.remove(_PATH)
    return 0

# natpy-test: kind=native-only expect=run
# summary: io and zipfile where NatPy answers in its own way -- writing in the middle of text already read, the U mode,
#   standard input read from a file put in its place, closing the standard streams, archives cut short, and base64
#   padding inside the data as CPython 3.14.11 reads it (earlier ones stop there)
# exercises: runtime/python/natpy_stdlib/io.py, runtime/python/natpy_stdlib/zipfile.py

from __future__ import annotations
import binascii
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


class _Letters(io.TextIOBase):
    """Only what a text stream must have: `readline` and what stands on it come from the base."""

    text: str
    at: int

    def __init__(self, text: str) -> None:
        self.text = text
        self.at = 0

    def read(self, size: int = -1) -> str:
        end: int = len(self.text) if size < 0 else self.at + size
        out: str = self.text[self.at:end]
        self.at += len(out)
        return out

    def write(self, s: str) -> int:
        self.text += s
        return len(s)

    def tell(self) -> int:
        return self.at

    def seek(self, pos: int, whence: int = 0) -> int:
        self.at = pos
        return pos

    def truncate(self, size: int | None = None) -> int:
        return 0

    def flush(self) -> None:
        pass

    def fileno(self) -> int:
        return -1

    def readable(self) -> bool:
        return True

    def writable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True


def test_stream_with_only_read() -> None:
    s: _Letters = _Letters("ab\ncd\n\ne")
    assert s.readline(1) == "a" and s.readline() == "b\n" and s.readline(0) == ""
    assert s.readlines() == ["cd\n", "\n", "e"] and s.readline() == ""
    s.seek(0)
    assert [line for line in s] == ["ab\n", "cd\n", "\n", "e"]


def _decoded(data: bytes, strict: bool) -> str:
    try:
        return repr(binascii.a2b_base64(data, strict_mode=strict))
    except binascii.Error as e:
        return str(e)


def test_base64_padding() -> None:
    assert _decoded(b"YW==YWJj", False) == "Incorrect padding" and _decoded(b"YW=J=", False) == "b'ab'"
    assert _decoded(b"YWJj==YWJj", False) == "b'abcabc'" and _decoded(b"YW===", False) == "b'a'"
    assert _decoded(b"YW==Y", True) == "Excess data after padding" == _decoded(b"YWJ=YWJj", True)
    assert _decoded(b"YW===", True) == "Excess padding not allowed" == _decoded(b"YWJj=", True)
    assert _decoded(b"YW=J", True) == "Discontinuous padding not allowed" and _decoded(b"=", True) == "Leading padding not allowed"


def __main__() -> int:
    test_base64_padding()
    test_stream_with_only_read()
    test_write_after_read()
    test_short_archives()
    os.remove(_PATH)
    if platform.system() != "Windows":
        test_standard_streams()
        os.remove(_PATH)
    return 0

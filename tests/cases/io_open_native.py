# natpy-test: kind=native-only expect=run
# summary: the NatPy-only side of io.open: the binary entry point io.open_binary (CPython's open(path, "rb")),
#   the binary-mode rejection of io.open, UTF-8 as the default encoding, the `with` target's readline/
#   readlines, Path.open_binary and Path.home/expanduser
# exercises: runtime/python/natpy_stdlib/io.py, runtime/python/natpy_stdlib/pathlib.py

from __future__ import annotations
import io
import os
import platform
from io import open, open_binary
from pathlib import Path

_TAG: str = "io_open_native_" + str(os.getpid())


def _check_binary_streams() -> None:
    path: str = _TAG + "_bin.dat"
    with open_binary(path, "wb") as out:
        assert out.write(b"\x00\x01\x02\xff\r\nabc\n") == 10
    with open_binary(path) as inp:
        assert inp.read(2) == b"\x00\x01"
        assert inp.readline() == b"\x02\xff\r\n"
        assert inp.readlines() == [b"abc\n"]
    with open_binary(path, "ab") as app:
        app.write(b"!")
    assert Path(path).read_bytes() == b"\x00\x01\x02\xff\r\nabc\n!"
    with open_binary(path, "r+b") as rw:
        rw.seek(1)
        rw.write(b"\x7f")
        rw.seek(0)
        assert rw.read(3) == b"\x00\x7f\x02"
    stream = Path(path).open_binary()
    assert stream.read() == b"\x00\x7f\x02\xff\r\nabc\n!"
    stream.close()
    os.remove(path)
    exists: bool = False
    try:
        open_binary(path + ".none")
    except FileNotFoundError:
        exists = True
    assert exists


def _check_text_entry_point() -> None:
    path: str = _TAG + "_text.txt"
    # a binary mode belongs to open_binary: one entry point cannot type both results
    rejected: bool = False
    try:
        open(path, "rb")
    except ValueError:
        rejected = True
    assert rejected
    rejected_text: bool = False
    try:
        open_binary(path, "rt")
    except ValueError:
        rejected_text = True
    assert rejected_text
    unbuffered: bool = False
    try:
        open(path, "w", 0)
    except ValueError:
        unbuffered = True
    assert unbuffered
    # UTF-8 is the default encoding on every platform
    with open(path, "w", newline="") as out:
        out.write("\u00e9\u4e2d")
    assert Path(path).read_bytes() == b"\xc3\xa9\xe4\xb8\xad"
    with open(path) as inp:
        assert inp.read() == "\u00e9\u4e2d"
    # a `with` target keeps the stream interface: readline/readlines/iteration/write/seek
    with open(path, "w+", newline="") as rw:
        rw.write("one\ntwo\nthree\n")
        rw.seek(0)
        assert rw.readline() == "one\n"
        assert rw.readlines() == ["two\n", "three\n"]
        rw.seek(0)
        count: int = 0
        for line in rw:
            count += len(line)
        assert count == 14
    os.remove(path)


def _check_home() -> None:
    if platform.system() == "Windows":
        return
    saved: str | None = os.getenv("HOME")
    os.environ["HOME"] = "/tmp/natpy-home"
    assert str(Path.home()) == "/tmp/natpy-home"
    assert str(Path("~/x/y").expanduser()) == "/tmp/natpy-home/x/y"
    assert str(Path("~user/x").expanduser()) == "~user/x"
    assert str(Path("a/~").expanduser()) == "a/~"
    if saved is not None:
        os.environ["HOME"] = saved


def __main__() -> int:
    _check_binary_streams()
    _check_text_entry_point()
    _check_home()
    return 0

# natpy-test: kind=case expect=run
# summary: io -- lines of every kind of stream with sizes and hints, use after close, seeks and truncations that fail or
#   go past the end, a text stream's position in the middle of a line, and the standard streams
# exercises: runtime/python/natpy_stdlib/io.py

from __future__ import annotations
import io
import os
import sys
from typing import Callable
from test_registry import ITestRegistry


def _path(tag: str) -> str:
    return "stdlib_cov_io_" + str(os.getpid()) + "_" + tag


def _file(tag: str, data: bytes) -> str:
    path: str = _path(tag)
    with io.FileIO(path, "wb") as f:
        f.write(data)
    return path


def _error(run: Callable[[], object | None]) -> str:
    try:
        run()
    except io.UnsupportedOperation:
        return "UnsupportedOperation"
    except ValueError as e:
        return "ValueError: " + str(e).rstrip(".")
    except OSError:
        return "OSError"
    return "nothing"


_CLOSED: str = "ValueError: I/O operation on closed file"


def _byte_lines(s: io.IOBase[bytes]) -> str:
    s.seek(0)
    shown: list[str] = [repr(s.readline(2)), repr(s.readline(0)), repr(s.readline())]
    s.seek(0)
    shown.append(repr(s.readlines(3)))
    shown.append(repr(s.readlines(0)))
    shown.append(repr(s.readlines()))
    s.seek(0)
    shown.append(repr(s.readlines(5)))
    s.seek(0)
    shown.append(repr([line for line in s]))
    s.seek(-2, 2)
    shown.append(repr(s.read()))
    s.seek(1)
    s.seek(2, 1)
    shown.append(str(s.tell()) + repr(s.read(2)) + repr(s.read(99)) + repr(s.read(1)))
    shown.append(repr(s.readline()) + repr(s.readline(5)))
    return " ".join(shown)


def test_binary_lines() -> None:
    data: bytes = b"abc\nd\n\nlast"
    path: str = _file("lines", data)
    expected: str = ("b'ab' b'' b'c\\n' [b'abc\\n'] [b'd\\n', b'\\n', b'last'] [] [b'abc\\n', b'd\\n'] [b'abc\\n', b'd\\n', b'\\n', b'last'] "
                     "b'st' 3b'\\nd'b'\\n\\nlast'b'' b''b''")
    raw: io.FileIO = io.FileIO(path, "rb")
    assert _byte_lines(raw) == expected
    assert raw.readable() and not raw.writable() and raw.seekable() and raw.fileno() > 2 and not raw.isatty()
    assert _byte_lines(io.BufferedReader(raw)) == expected and _byte_lines(io.BytesIO(data)) == expected
    raw.close()
    with io.BufferedRandom(io.FileIO(path, "r+b")) as both:
        assert _byte_lines(both) == expected
    os.remove(path)


def test_read_ahead() -> None:
    path: str = _file("ahead", b"abc\ndefgh\nij")
    r: io.BufferedReader = io.BufferedReader(io.FileIO(path, "rb"))
    assert r.readline() == b"abc\n" and r.tell() == 4 and r.read(2) == b"de" and r.read(0) == b"" and r.tell() == 6
    assert r.seek(1, 1) == 7 and r.readline(1) == b"g" and r.read() == b"h\nij" and r.read() == b""
    r.seek(0)
    assert r.readline(2) == b"ab" and r.readline(2) == b"c\n" and r.readline(99) == b"defgh\n" and r.read(100) == b"ij"
    r.close()
    r.close()
    os.remove(path)


def _check_closing(s: io.IOBase[bytes]) -> None:
    assert not s.closed
    s.close()
    s.close()
    assert s.closed
    assert _error(s.tell) == _error(s.seekable) == _error(s.isatty) == _CLOSED
    assert _error(lambda: s.read()) != "nothing" and _error(s.fileno) != "nothing"


def test_closed_streams() -> None:
    path: str = _file("closed", b"a\n")
    streams: list[io.IOBase[bytes]] = [
        io.FileIO(path, "rb"), io.BufferedReader(io.FileIO(path, "rb")), io.BufferedRandom(io.FileIO(path, "r+b")),
        io.BytesIO(b"a"), io.BufferedWriter(io.FileIO(path, "r+b")),
    ]
    for s in streams:
        _check_closing(s)
    text: io.TextIOWrapper = io.open(path)
    memory: io.StringIO = io.StringIO("x")
    text.close()
    text.close()
    memory.close()
    assert _error(text.tell) == _error(memory.tell) == _error(memory.read) == _error(memory.getvalue) == _CLOSED
    assert _error(lambda: text.read()) == _error(lambda: memory.write("a")) == _error(text.flush) == _CLOSED
    os.remove(path)


def test_failing_operations() -> None:
    path: str = _file("fails", b"abcdef")
    raw: io.FileIO = io.FileIO(path, "r+b")
    assert _error(lambda: raw.seek(-1)) == "OSError" and _error(lambda: raw.truncate(-1)) == "OSError"
    assert raw.seek(3) == 3 and raw.truncate() == 3 and raw.truncate(2) == 2 and raw.seek(0, 2) == 2
    raw.close()
    reader: io.BufferedReader = io.BufferedReader(io.FileIO(path, "rb"))
    assert _error(lambda: reader.truncate()) == _error(lambda: reader.write(b"a")) == "UnsupportedOperation"
    assert reader.readable() and not reader.writable() and reader.seekable()
    reader.flush()
    reader.close()
    writer: io.BufferedWriter = io.BufferedWriter(io.FileIO(path, "wb"))
    assert _error(lambda: writer.read()) == "UnsupportedOperation"
    assert not writer.readable() and writer.writable() and writer.seekable() and writer.fileno() > 2
    writer.write(b"12345")
    writer.seek(2)
    assert writer.tell() == 2 and writer.truncate(4) == 4
    writer.close()
    both: io.BufferedRandom = io.BufferedRandom(io.FileIO(path, "r+b"))
    both.seek(1)
    both.write(b"X")
    both.flush()
    both.seek(0)
    assert both.read() == b"1X34" and both.truncate(1) == 1 and both.fileno() > 2 and both.readable() and both.writable()
    both.close()
    os.remove(path)
    assert _error(lambda: io.FileIO(path, "rb")) == "OSError"


def test_memory_streams() -> None:
    b: io.BytesIO = io.BytesIO(b"abc")
    b.seek(1)
    assert b.write(b"XYZ") == 3 and b.getvalue() == b"aXYZ"
    b.seek(6)
    b.write(b"!")
    assert b.getvalue() == b"aXYZ\x00\x00!" and b.read() == b"" and b.truncate(99) == 99 and b.truncate(2) == 2
    assert b.tell() == 7 and b.write(b"") == 0 and b.readline() == b"" and b.seek(-1, 2) >= 1 and b.read() == b"X"
    b.seek(1)
    assert b.readline(99) == b"X" and b.seek(1) == 1 and b.truncate() == 1 and b.getvalue()[:1] == b"a"
    assert _error(lambda: b.seek(-1)).startswith("ValueError") and _error(lambda: b.seek(0, 7)).startswith("ValueError")
    assert _error(lambda: b.truncate(-1)).startswith("ValueError") and _error(b.fileno) == "UnsupportedOperation"
    b.writelines([b"1", b"2"])
    assert b.readable() and b.writable() and b.seekable() and not b.isatty()

    s: io.StringIO = io.StringIO("ab\ncd")
    assert s.readline(1) == "a" and s.readline(9) == "b\n" and s.read(99) == "cd" and s.readline() == ""
    assert s.seek(0, 2) == 5 and s.seek(0, 1) == 5 and s.truncate() == 5 and s.truncate(9) == 9 and s.truncate(3) == 3
    s.seek(1)
    assert s.truncate() == 1 and s.getvalue() == "a"
    s.seek(3)
    assert s.write("") == 0 and s.getvalue() == "a"
    s.write("z")
    s.seek(0)
    s.write("AB")
    assert s.getvalue() == "AB\x00z" and s.readlines(1) == ["\x00z"] and s.seek(0, 1) == 4
    assert _error(lambda: s.seek(0, 9)).startswith("ValueError") and _error(lambda: s.seek(1, 1)) == "OSError"
    assert _error(lambda: s.seek(-1)).startswith("ValueError") and _error(lambda: s.truncate(-1)).startswith("ValueError")
    assert s.readable() and s.writable() and s.seekable()


def test_text_positions() -> None:
    path: str = _file("text", b"\xc3\xa9ab\r\ncd\nlast")
    t: io.TextIOWrapper = io.open(path, "r+", encoding="utf-8")
    assert t.encoding == "utf-8" and t.errors == "strict" and t.readable() and t.writable() and t.seekable()
    assert t.fileno() > 2 and not t.isatty()
    assert t.read(4) == "\u00e9ab\n" and t.readline(1) == "c" and t.tell() == 7 and t.readlines() == ["d\n", "last"]
    assert _error(lambda: t.seek(1, 1)) == _error(lambda: t.seek(1, 2)) == "UnsupportedOperation"
    assert t.seek(0, 2) == 13 and t.seek(0) == 0
    assert t.read(0) == "" and t.readline(0) == "" and [line for line in t] == ["\u00e9ab\n", "cd\n", "last"]
    t.seek(0)
    assert t.readlines(8) == ["\u00e9ab\n", "cd\n", "last"] and t.seek(0) == 0
    assert t.read(4) == "\u00e9ab\n" and t.seek(0, 1) > 0 and t.seek(0) == 0
    assert t.readlines(1) == ["\u00e9ab\n"] and t.read(100) == "cd\nlast"
    t.seek(0)
    assert t.truncate(3) == 3 and t.read() == "\u00e9a"
    t.close()
    os.remove(path)


def test_byte_order_mark() -> None:
    path: str = _file("bom", b"\xef\xbb\xbfab\n")
    for name in ("utf-8-sig", "UTF_8_SIG"):
        with io.open(path, encoding=name) as marked:
            assert marked.read() == "ab\n"
            marked.seek(4)
            assert marked.read() == "b\n"
    with io.open(path, "w", encoding="utf-8-sig") as out:
        out.write("")
        out.write("x")
        out.write("y")
    with io.FileIO(path, "rb") as raw:
        assert raw.read() == b"\xef\xbb\xbfxy"
    with io.open(path, "w", encoding="utf-8") as plain:
        plain.write("no mark")
    with io.open(path, encoding="utf-8-sig") as unmarked:
        assert unmarked.read() == "no mark"
    os.remove(path)


def test_standard_streams() -> None:
    assert sys.stdin.fileno() == 0 and sys.stdout.fileno() == 1 and sys.stderr.fileno() == 2
    assert sys.stdin.readable() and not sys.stdin.writable() and sys.stdout.writable() and not sys.stdout.readable()
    sys.stdout.flush()
    sys.stderr.flush()
    assert not sys.stdout.closed


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_binary_lines, test_binary_lines.__name__)
    registry.add_test_method(test_read_ahead, test_read_ahead.__name__)
    registry.add_test_method(test_closed_streams, test_closed_streams.__name__)
    registry.add_test_method(test_failing_operations, test_failing_operations.__name__)
    registry.add_test_method(test_memory_streams, test_memory_streams.__name__)
    registry.add_test_method(test_text_positions, test_text_positions.__name__)
    registry.add_test_method(test_byte_order_mark, test_byte_order_mark.__name__)
    registry.add_test_method(test_standard_streams, test_standard_streams.__name__)

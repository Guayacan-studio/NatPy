# natpy-test: kind=case expect=run
# summary: str/bytes hashing (cached, word-at-a-time), str.isascii, BufferedReader read-ahead with tell/seek,
#   FileIO.read, bytes/bytearray concatenation, and glob patterns with many stars that fail to match
# exercises: 05-stdlib/scope-triage.md
from __future__ import annotations
import io
import os
from pathlib import Path
from test_registry import ITestRegistry


def _root(tag: str) -> str:
    return "hash_and_binary_io_" + str(os.getpid()) + "_" + tag


def test_str_and_bytes_hash() -> None:
    a = "hello" + " world"
    b = "hello world"
    assert hash(a) == hash(b)
    assert hash(a) == hash(a)
    assert hash("") == hash("")
    assert hash("héllo wörld, ünïcode") == hash("héllo " + "wörld, ünïcode")
    d: dict[str, int] = {}
    for i in range(500):
        d["key" + str(i)] = i
    for i in range(500):
        assert d["key" + str(i)] == i
    assert hash(b"abc" + b"def") == hash(b"abcdef")
    assert hash(b"") == hash(b"")
    assert hash("x" * 100) == hash("x" * 50 + "x" * 50)
    assert {"a" * 17, "a" * 17 + ""} == {"a" * 17}


def test_isascii() -> None:
    assert "".isascii()
    assert "abc".isascii()
    assert not "abé".isascii()
    assert not "日本".isascii()
    assert ("abc" + "def").isascii()
    assert not ("abc" + "é").isascii()
    assert "é"[0:0].isascii()


def test_buffered_reader_lines_tell_and_seek() -> None:
    path = _root("lines")
    lines = [str(i) + ("x" * (i % 7)) for i in range(5000)]
    Path(path).write_bytes(("\n".join(lines) + "\n").encode())
    r = io.BufferedReader(io.FileIO(path, "rb"))
    first = r.readline()
    assert first == b"0\n"
    assert r.tell() == 2
    assert r.read(3) == b"1x\n"
    assert r.tell() == 5
    nxt = r.readline()
    assert nxt == b"2xx\n"
    assert r.tell() == 9
    r.seek(0)
    count = 0
    for line in r:
        assert line == (lines[count] + "\n").encode()
        count += 1
    assert count == 5000
    assert r.readline() == b""
    r.seek(2)
    assert r.readline(1) == b"1"
    assert r.readline(10) == b"x\n"
    r.seek(-6, 2)
    tail = r.read()
    assert tail == (lines[-1] + "\n").encode()[-6:]
    r.seek(3)
    r.readline()
    assert r.read(0) == b""
    pos = r.tell()
    r.seek(2, 1)
    assert r.tell() == pos + 2
    r.seek(0)
    rest = r.read()
    assert len(rest) == len("\n".join(lines) + "\n")
    r.close()
    os.remove(path)


def test_file_read_and_concatenation() -> None:
    path = _root("raw")
    data = bytes(range(256)) * 40
    Path(path).write_bytes(data)
    r = io.FileIO(path, "rb")
    assert r.read(10) == data[:10]
    assert r.read() == data[10:]
    assert r.read() == b""
    r.close()
    os.remove(path)
    ba = bytearray(b"ab")
    ba += b"cd"
    assert ba == bytearray(b"abcd")
    ba += bytearray(b"ef")
    assert ba == bytearray(b"abcdef")
    assert b"abc" + b"de" == b"abcde"
    assert bytearray(b"abc") + b"de" == bytearray(b"abcde")
    big = b""
    for i in range(50):
        big = big + bytes(range(200))
    assert len(big) == 10000


def test_glob_with_many_stars() -> None:
    root = _root("glob")
    Path(root).mkdir()
    (Path(root) / ("a" * 24 + ".txt")).write_text("1")
    (Path(root) / "abcabcabc.txt").write_text("2")
    miss = [m.name for m in Path(root).glob("*a*a*a*a*a*b")]
    assert miss == []
    hit = [m.name for m in Path(root).glob("*a*a*a*a*.txt")]
    assert hit == ["a" * 24 + ".txt"]
    mixed = [m.name for m in Path(root).glob("a?c*[bc]*c.t[x]t")]
    assert mixed == ["abcabcabc.txt"]
    star_only = sorted([m.name for m in Path(root).glob("***")])
    assert star_only == sorted(["a" * 24 + ".txt", "abcabcabc.txt"])
    (Path(root) / ("a" * 24 + ".txt")).unlink()
    (Path(root) / "abcabcabc.txt").unlink()
    Path(root).rmdir()


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_str_and_bytes_hash, test_str_and_bytes_hash.__name__)
    registry.add_test_method(test_isascii, test_isascii.__name__)
    registry.add_test_method(test_buffered_reader_lines_tell_and_seek, test_buffered_reader_lines_tell_and_seek.__name__)
    registry.add_test_method(test_file_read_and_concatenation, test_file_read_and_concatenation.__name__)
    registry.add_test_method(test_glob_with_many_stars, test_glob_with_many_stars.__name__)

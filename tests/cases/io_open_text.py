# natpy-test: kind=case expect=run
# summary: io.open text files against the CPython oracle -- modes r/w/a/x/+, encodings (utf-8, utf-8-sig, ascii,
#          latin-1) and error handlers, newline translation (None, "", "\n", "\r", "\r\n") on both directions,
#          readline/readlines/iteration/read(size), tell/seek, context managers, error classes, large non-ASCII
#          files (line iteration must be linear), csv over a real file with multi-line cells, and Path.open/
#          read_text/write_text/touch
# exercises: runtime/python/natpy_stdlib/io.py, runtime/python/natpy_stdlib/pathlib.py

from __future__ import annotations
import csv
import os
from io import open
from pathlib import Path
from test_registry import ITestRegistry

_TAG: str = "io_open_text_" + str(os.getpid())


def _path(name: str) -> str:
    return _TAG + "_" + name


def _bytes_of(path: str) -> bytes:
    return Path(path).read_bytes()


def _put(path: str, data: bytes) -> None:
    Path(path).write_bytes(data)


def _remove(path: str) -> None:
    Path(path).unlink(missing_ok=True)


def test_write_then_read_utf8() -> None:
    path: str = _path("utf8.txt")
    text: str = "caf\u00e9 \u00fcber \u4e2d\u6587 \U0001f600\nsecond line\n"
    with open(path, "w", encoding="utf-8", newline="") as out:
        assert out.write(text) == len(text)
        assert out.writable()
    assert _bytes_of(path) == text.encode("utf-8")
    with open(path, "r", encoding="utf-8", newline="") as inp:
        assert inp.readable()
        assert inp.read() == text
    f = open(path, encoding="utf-8")
    assert not f.closed
    f.close()
    assert f.closed
    _remove(path)


def test_readline_readlines_iteration() -> None:
    path: str = _path("lines.txt")
    _put(path, b"alpha\nbeta\n\ngamma")
    with open(path, encoding="utf-8") as f:
        assert f.readline() == "alpha\n"
        assert f.readline() == "beta\n"
        assert f.readline() == "\n"
        assert f.readline() == "gamma"
        assert f.readline() == ""
        assert f.readline() == ""
    with open(path, encoding="utf-8") as f:
        assert f.readlines() == ["alpha\n", "beta\n", "\n", "gamma"]
    with open(path, encoding="utf-8") as f:
        seen: list[str] = []
        for line in f:
            seen.append(line)
        assert seen == ["alpha\n", "beta\n", "\n", "gamma"]
    with open(path, encoding="utf-8") as f:
        assert f.readline(3) == "alp"
        assert f.readline(3) == "ha\n"
        assert f.read(2) == "be"
        assert f.read(100) == "ta\n\ngamma"
        assert f.read() == ""
    with open(path, encoding="utf-8") as f:
        assert f.read(0) == ""
        assert f.read(-1) == "alpha\nbeta\n\ngamma"
    _remove(path)


def test_newline_translation_on_read() -> None:
    path: str = _path("crlf.txt")
    _put(path, b"one\r\ntwo\rthree\nfour")
    with open(path, encoding="utf-8") as f:
        assert f.read() == "one\ntwo\nthree\nfour"
    with open(path, encoding="utf-8", newline=None) as f:
        assert f.readlines() == ["one\n", "two\n", "three\n", "four"]
    with open(path, encoding="utf-8", newline="") as f:
        assert f.readlines() == ["one\r\n", "two\r", "three\n", "four"]
    with open(path, encoding="utf-8", newline="\n") as f:
        assert f.readlines() == ["one\r\n", "two\rthree\n", "four"]
    with open(path, encoding="utf-8", newline="\r") as f:
        assert f.readlines() == ["one\r", "\ntwo\r", "three\nfour"]
    with open(path, encoding="utf-8", newline="\r\n") as f:
        assert f.readlines() == ["one\r\n", "two\rthree\nfour"]
    _remove(path)


def test_newline_translation_on_write() -> None:
    path: str = _path("write_nl.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("a\nb\n")
    assert _bytes_of(path) == ("a" + os.linesep + "b" + os.linesep).encode("ascii")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("a\nb\r\n")
    assert _bytes_of(path) == b"a\nb\r\n"
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("a\nb\n")
    assert _bytes_of(path) == b"a\nb\n"
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write("a\nb\n")
    assert _bytes_of(path) == b"a\r\nb\r\n"
    with open(path, "w", encoding="utf-8", newline="\r") as f:
        f.write("a\nb\n")
    assert _bytes_of(path) == b"a\rb\r"
    bad: bool = False
    try:
        open(path, "w", encoding="utf-8", newline="x")
    except ValueError:
        bad = True
    assert bad
    _remove(path)


def test_modes() -> None:
    path: str = _path("modes.txt")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("first\n")
    with open(path, "a", encoding="utf-8", newline="") as f:
        f.write("second\n")
    assert _bytes_of(path) == b"first\nsecond\n"
    with open(path, "r+", encoding="utf-8", newline="") as f:
        assert f.readline() == "first\n"
        f.seek(f.tell())
        f.write("SECOND")
    assert _bytes_of(path) == b"first\nSECOND\n"
    with open(path, "w+", encoding="utf-8", newline="") as f:
        f.write("abc\ndef\n")
        f.seek(0)
        assert f.read() == "abc\ndef\n"
    with open(path, "a+", encoding="utf-8", newline="") as f:
        f.write("ghi\n")
        f.seek(0)
        assert f.read() == "abc\ndef\nghi\n"
    with open(path, "rt", encoding="utf-8") as f:
        assert f.readline() == "abc\n"
    exists: bool = False
    try:
        open(path, "x", encoding="utf-8")
    except FileExistsError:
        exists = True
    assert exists
    _remove(path)
    with open(path, "x", encoding="utf-8", newline="") as f:
        f.write("new")
    assert _bytes_of(path) == b"new"
    _remove(path)


def test_errors_and_bad_modes() -> None:
    missing: bool = False
    try:
        open(_path("no_such_file.txt"), encoding="utf-8")
    except FileNotFoundError:
        missing = True
    assert missing
    for bad_mode in ["", "rw", "rr", "z", "rbt", "r++", "w x"]:
        raised: bool = False
        try:
            open(_path("x.txt"), bad_mode)
        except ValueError:
            raised = True
        assert raised
    in_missing_dir: bool = False
    try:
        open(_path("no_dir") + "/file.txt", "w", encoding="utf-8")
    except FileNotFoundError:
        in_missing_dir = True
    assert in_missing_dir
    f = open(_path("closed.txt"), "w", encoding="utf-8")
    f.close()
    use_closed: bool = False
    try:
        f.write("x")
    except ValueError:
        use_closed = True
    assert use_closed
    _remove(_path("closed.txt"))
    unknown_codec: bool = False
    try:
        open(_path("codec.txt"), "w", encoding="no-such-codec")
    except LookupError:
        unknown_codec = True
    assert unknown_codec
    _remove(_path("codec.txt"))


def test_encodings() -> None:
    path: str = _path("enc.txt")
    _put(path, b"\xef\xbb\xbfhello\n")
    with open(path, encoding="utf-8-sig") as f:
        assert f.read() == "hello\n"
    with open(path, encoding="utf-8", newline="") as f:
        assert f.read() == "\ufeffhello\n"
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        f.write("abc")
        f.write("def")
    assert _bytes_of(path) == b"\xef\xbb\xbfabcdef"
    with open(path, "a", encoding="utf-8-sig", newline="") as f:
        f.write("!")
    assert _bytes_of(path) == b"\xef\xbb\xbfabcdef!"
    with open(path, "w", encoding="latin-1", newline="") as f:
        f.write("caf\u00e9")
    assert _bytes_of(path) == b"caf\xe9"
    with open(path, encoding="latin-1") as f:
        assert f.read() == "caf\u00e9"
    unencodable: bool = False
    try:
        with open(path, "w", encoding="ascii") as f:
            f.write("caf\u00e9")
    except UnicodeEncodeError:
        unencodable = True
    assert unencodable
    with open(path, "w", encoding="ascii", errors="replace", newline="") as f:
        f.write("caf\u00e9")
    assert _bytes_of(path) == b"caf?"
    _put(path, b"ok\xffok")
    undecodable: bool = False
    try:
        with open(path, encoding="utf-8") as f:
            f.read()
    except UnicodeDecodeError:
        undecodable = True
    assert undecodable
    with open(path, encoding="utf-8", errors="replace") as f:
        assert f.read() == "ok\ufffdok"
    with open(path, encoding="utf-8", errors="ignore") as f:
        assert f.read() == "okok"
    _remove(path)


def test_tell_and_seek() -> None:
    path: str = _path("tell.txt")
    _put(path, "h\u00e9llo\nw\u00f6rld\nlast\n".encode("utf-8"))
    with open(path, encoding="utf-8", newline="") as f:
        assert f.tell() == 0
        first: str = f.readline()
        assert first == "h\u00e9llo\n"
        mark: int = f.tell()
        assert mark == len(first.encode("utf-8"))
        assert f.readline() == "w\u00f6rld\n"
        f.seek(mark)
        assert f.readline() == "w\u00f6rld\n"
        f.seek(0)
        assert f.read(3) == "h\u00e9l"
        f.seek(0)
        assert f.readlines() == ["h\u00e9llo\n", "w\u00f6rld\n", "last\n"]
    _remove(path)


def test_large_non_ascii_file_is_read_linearly() -> None:
    path: str = _path("large.txt")
    line: str = "caf\u00e9 cr\u00e8me br\u00fbl\u00e9e \u4e2d\u6587 0123456789\n"
    count: int = 20000
    with open(path, "w", encoding="utf-8", newline="") as out:
        i: int = 0
        while i < count:
            out.write(line)
            i += 1
    total: int = 0
    lines: int = 0
    with open(path, encoding="utf-8", newline="") as inp:
        for row in inp:
            lines += 1
            total += len(row)
    assert lines == count
    assert total == count * len(line)
    everything: list[str] = []
    with open(path, encoding="utf-8", newline="") as inp:
        everything = inp.readlines()
    assert len(everything) == count
    assert everything[count - 1] == line
    _remove(path)


def test_csv_over_a_real_file_with_multiline_cells() -> None:
    path: str = _path("cells.csv")
    rows: list[list[str]] = [
        ["key", "english", "spanish"],
        ["greeting", "Hello,\nfriend", "Hola,\namigo"],
        ["quote", 'He said "hi"', "Dijo \u00abhola\u00bb"],
        ["blank", "", "l\u00ednea1\n\nl\u00ednea3"],
    ]
    with open(path, "w", encoding="utf-8", newline="") as out:
        writer = csv.writer(out)
        writer.writerows(rows)
    back: list[list[str]] = []
    with open(path, encoding="utf-8", newline="") as inp:
        for row in csv.reader(inp):
            back.append(row)
    assert back == rows
    _remove(path)


def test_path_open_read_write_touch() -> None:
    path: str = _path("pathio.txt")
    p: Path = Path(path)
    assert p.write_text("h\u00e9llo\nworld\n", encoding="utf-8", newline="") == 12
    assert p.read_text(encoding="utf-8", newline="") == "h\u00e9llo\nworld\n"
    with p.open("r", encoding="utf-8") as f:
        assert f.readline() == "h\u00e9llo\n"
    with p.open("a", encoding="utf-8", newline="") as f:
        f.write("more\n")
    assert p.read_text(encoding="utf-8", newline="") == "h\u00e9llo\nworld\nmore\n"
    p.unlink()
    assert not p.exists()
    p.touch()
    assert p.exists()
    assert p.read_text(encoding="utf-8") == ""
    p.touch()
    exists: bool = False
    try:
        p.touch(exist_ok=False)
    except FileExistsError:
        exists = True
    assert exists
    p.unlink()


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_write_then_read_utf8, test_write_then_read_utf8.__name__)
    registry.add_test_method(test_readline_readlines_iteration, test_readline_readlines_iteration.__name__)
    registry.add_test_method(test_newline_translation_on_read, test_newline_translation_on_read.__name__)
    registry.add_test_method(test_newline_translation_on_write, test_newline_translation_on_write.__name__)
    registry.add_test_method(test_modes, test_modes.__name__)
    registry.add_test_method(test_errors_and_bad_modes, test_errors_and_bad_modes.__name__)
    registry.add_test_method(test_encodings, test_encodings.__name__)
    registry.add_test_method(test_tell_and_seek, test_tell_and_seek.__name__)
    registry.add_test_method(
        test_large_non_ascii_file_is_read_linearly, test_large_non_ascii_file_is_read_linearly.__name__
    )
    registry.add_test_method(
        test_csv_over_a_real_file_with_multiline_cells, test_csv_over_a_real_file_with_multiline_cells.__name__
    )
    registry.add_test_method(test_path_open_read_write_touch, test_path_open_read_write_touch.__name__)

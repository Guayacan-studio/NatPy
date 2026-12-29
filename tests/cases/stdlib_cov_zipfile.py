# natpy-test: kind=case expect=run
# summary: zipfile -- the stream open() returns (seeks, lines, what it refuses), and archives damaged one field at a time
# exercises: runtime/python/natpy_stdlib/zipfile.py

from __future__ import annotations
import io
import os
import struct
import zipfile
import zlib
from typing import Callable
from test_registry import ITestRegistry

_TEXT: bytes = b"one\ntwo\nend"


def _archive(crc: int = -1, size: int = -1, local: bytes = b"PK\x03\x04", central: bytes = b"PK\x01\x02",
             offset: int = 0, entries: int = 1, method: int = 0) -> bytes:
    sum: int = zlib.crc32(_TEXT) if crc < 0 else crc
    stored: int = len(_TEXT) if size < 0 else size
    head: bytes = struct.pack("<4s5H3L2H", local, 20, 0, method, 0, 0, sum, stored, len(_TEXT), 1, 0) + b"a" + _TEXT
    directory: bytes = struct.pack("<4s6H3L5H2L", central, 20, 20, 0, method, 0, 0, sum, stored, len(_TEXT), 1, 0, 0, 0,
                                   0, 0, offset) + b"a"
    tail: bytes = struct.pack("<4s4H2LH", b"PK\x05\x06", 0, 0, entries, entries, len(directory), len(head), 0)
    return head + directory + tail


def _path(tag: str) -> str:
    return "stdlib_cov_zipfile_" + str(os.getpid()) + "_" + tag


def _written(tag: str, data: bytes) -> str:
    path: str = _path(tag)
    with io.FileIO(path, "wb") as f:
        f.write(data)
    return path


def _error(run: Callable[[], object | None]) -> str:
    try:
        run()
    except zipfile.BadZipFile:
        return "BadZipFile"
    except io.UnsupportedOperation:
        return "UnsupportedOperation"
    except NotImplementedError:
        return "NotImplementedError"
    except ValueError:
        return "ValueError"
    return "nothing"


def _reading(data: bytes) -> str:
    path: str = _written("damaged", data)
    result: str = _error(lambda: _read(path))
    os.remove(path)
    return result


def _read(path: str) -> None:
    with zipfile.ZipFile(path) as z:
        with z.open("a") as member:
            assert member.read() == _TEXT


def test_damaged_archives() -> None:
    whole: bytes = _archive()
    assert _reading(whole) == "nothing"
    assert _reading(b"PK") == "BadZipFile" and _reading(b"x" * 100) == "BadZipFile"
    assert _reading(_archive(central=b"PK??")) == "BadZipFile"
    assert _reading(_archive(local=b"PK??")) == "BadZipFile" and _reading(_archive(crc=1)) == "BadZipFile"
    assert _reading(_archive(method=99)) == "NotImplementedError"


def test_member_stream() -> None:
    path: str = _written("stream", _archive())
    z: zipfile.ZipFile = zipfile.ZipFile(path)
    z.setpassword(b"")
    member = z.open("a")
    assert member.readable() and not member.writable() and member.seekable()
    assert _error(lambda: member.write(b"x")) == _error(lambda: member.truncate()) == "UnsupportedOperation"
    assert member.readline() == b"one\n" and member.tell() == 4 and member.read(2) == b"tw" and member.read(99) == b"o\nend"
    assert member.seek(4) == 4 and member.seek(2, 1) == 6 and member.seek(-3, 2) == 8 and member.read() == b"end"
    assert member.seek(-99, 1) == 0 and member.seek(99) == len(_TEXT) and member.read(1) == b"" and member.read() == b""
    assert _error(lambda: member.seek(0, 5)) == "ValueError"
    member.close()
    assert member.closed and _error(lambda: member.read()) == "ValueError"
    z.close()
    z.close()
    assert _error(lambda: z.open("a")) == "ValueError"
    os.remove(path)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_damaged_archives, test_damaged_archives.__name__)
    registry.add_test_method(test_member_stream, test_member_stream.__name__)

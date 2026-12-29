# natpy-test: kind=case expect=run
# summary: every io stream iterates its lines (text streams as str, binary streams as bytes) and is a
#   `typing.IO[...]` -- so a stream is accepted where an `IO[str]` / `Iterable[str]` is expected -- and
#   `csv.reader` takes a stream directly, with the default `dialect="excel"` spelled out.
# exercises: runtime/python/natpy_stdlib/io.py, runtime/python/natpy_stdlib/typing.py, runtime/python/natpy_stdlib/csv.py

from __future__ import annotations

import io
from csv import reader
from typing import IO

from test_registry import ITestRegistry


def io_iteration__count_fields(fp: IO[str]) -> int:
    total: int = 0
    for row in reader(fp, dialect="excel", delimiter=",", quotechar='"'):
        total += len(row)

    return total


def io_iteration__first_line(fp: IO[str]) -> str:
    for line in fp:
        return line

    return ""


def test_string_io_iterates_lines() -> None:
    lines: list[str] = []
    for line in io.StringIO("one\ntwo\nthree"):
        lines.append(line)

    assert lines == ["one\n", "two\n", "three"]


def test_bytes_io_iterates_lines() -> None:
    lines: list[bytes] = []
    for line in io.BytesIO(b"ab\ncd\n"):
        lines.append(line)

    assert lines == [b"ab\n", b"cd\n"]


def test_stream_is_a_typing_io() -> None:
    assert io_iteration__first_line(io.StringIO("head\ntail\n")) == "head\n"
    assert io_iteration__first_line(io.StringIO("")) == ""


def test_csv_reader_reads_a_stream_directly() -> None:
    assert io_iteration__count_fields(io.StringIO("a,b\nc,d,e\n")) == 5
    assert io_iteration__count_fields(io.StringIO('"x,y",z\n')) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_string_io_iterates_lines, test_string_io_iterates_lines.__name__)
    registry.add_test_method(test_bytes_io_iterates_lines, test_bytes_io_iterates_lines.__name__)
    registry.add_test_method(test_stream_is_a_typing_io, test_stream_is_a_typing_io.__name__)
    registry.add_test_method(
        test_csv_reader_reads_a_stream_directly, test_csv_reader_reads_a_stream_directly.__name__
    )

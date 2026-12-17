# natpy-test: kind=native-only expect=run
# summary: `bytes.buffer_info()`/`bytearray.buffer_info()` return `(address, length)` like `array.array.buffer_info`;
#   CPython's bytes types have no such method (they expose the buffer protocol instead)
# exercises: 02-runtime-library/collections.md §8

from __future__ import annotations

from array import array

from natpy import __emit_cpp__


def test_bytes_buffer_info_reports_length_and_stable_address() -> None:
    data = b"hello"
    info = data.buffer_info()
    assert info[1] == 5
    assert info[0] != 0
    assert data.buffer_info() == info


def test_bytearray_buffer_info_tracks_length() -> None:
    buf = bytearray(b"abc")
    info = buf.buffer_info()
    assert info[1] == 3
    assert info[0] != 0
    buf.append(100)
    assert buf.buffer_info()[1] == 4


def test_empty_buffers_report_zero_length() -> None:
    assert b"".buffer_info()[1] == 0
    assert bytearray().buffer_info()[1] == 0


def test_bytes_and_array_share_the_address_signature() -> None:
    raw = bytearray(b"\x01\x02\x03\x04")
    info = raw.buffer_info()
    arr = array("B", raw)
    assert arr.buffer_info()[1] == info[1]


def test_distinct_buffers_have_distinct_addresses() -> None:
    a = bytearray(b"aaaa")
    b = bytearray(b"bbbb")
    assert a.buffer_info()[0] != b.buffer_info()[0]


def test_write_through_address_is_visible() -> None:
    buf = bytearray(b"\x00\x00\x00\x00")
    addr = buf.buffer_info()[0]
    __emit_cpp__("reinterpret_cast<uint8_t*>(addr)[2] = 7;")
    assert buf[2] == 7
    assert buf[0] == 0


def __main__() -> int:
    test_bytes_buffer_info_reports_length_and_stable_address()
    test_bytearray_buffer_info_tracks_length()
    test_empty_buffers_report_zero_length()
    test_bytes_and_array_share_the_address_signature()
    test_distinct_buffers_have_distinct_addresses()
    test_write_through_address_is_visible()
    return 0

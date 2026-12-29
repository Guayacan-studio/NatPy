# natpy-test: kind=case expect=run
# summary: struct.pack_into / iter_unpack / Struct, and bytearray buffers
#   accepted by unpack/unpack_from
# exercises: runtime/python/natpy_stdlib/struct.py, natpy_stdlib/struct.py

from __future__ import annotations
import struct
from typing import cast
from test_registry import ITestRegistry


def test_pack_into() -> None:
    buf: bytearray = bytearray(8)
    struct.pack_into(">HI", buf, 1, 258, 16909060)
    assert bytes(buf) == b"\x00\x01\x02\x01\x02\x03\x04\x00"
    struct.pack_into("<B", buf, -1, 255)
    assert buf[7] == 255
    raised: bool = False
    try:
        struct.pack_into(">I", buf, 6, 1)
    except struct.error:
        raised = True
    assert raised
    raised = False
    try:
        struct.pack_into(">I", buf, -3, 1)
    except struct.error:
        raised = True
    assert raised


def pack_into_error(buf: bytearray, offset: int) -> str:
    try:
        struct.pack_into(">I", buf, offset, 1)
    except struct.error as e:
        return str(e)
    return "no error"


def test_pack_into_error_messages() -> None:
    # The message reports offset + size, the smallest buffer that would have fit.
    assert pack_into_error(bytearray(4), 2) == (
        "pack_into requires a buffer of at least 6 bytes for packing 4 bytes at offset 2 (actual buffer size is 4)")
    assert pack_into_error(bytearray(8), 6) == (
        "pack_into requires a buffer of at least 10 bytes for packing 4 bytes at offset 6 (actual buffer size is 8)")
    assert pack_into_error(bytearray(4), 5) == (
        "pack_into requires a buffer of at least 9 bytes for packing 4 bytes at offset 5 (actual buffer size is 4)")
    assert pack_into_error(bytearray(4), 4) == (
        "pack_into requires a buffer of at least 8 bytes for packing 4 bytes at offset 4 (actual buffer size is 4)")
    assert pack_into_error(bytearray(4), -1) == "no space to pack 4 bytes at offset -1"
    assert pack_into_error(bytearray(8), -3) == "no space to pack 4 bytes at offset -3"
    assert pack_into_error(bytearray(4), -5) == "offset -5 out of range for 4-byte buffer"
    assert pack_into_error(bytearray(4), 0) == "no error"
    assert pack_into_error(bytearray(8), -4) == "no error"
    assert pack_into_error(bytearray(8), 4) == "no error"


def test_iter_unpack() -> None:
    data: bytes = struct.pack("<hh", 1, -2) + struct.pack("<hh", 3, -4)
    seen: list[int] = []
    for rec in struct.iter_unpack("<hh", data):
        seen.append(cast(int, rec[0]))
        seen.append(cast(int, rec[1]))
    assert seen == [1, -2, 3, -4]
    empty: int = 0
    for rec in struct.iter_unpack("<hh", b""):
        empty += 1
    assert empty == 0
    raised: bool = False
    try:
        struct.iter_unpack("<hh", b"abcde")
    except struct.error:
        raised = True
    assert raised
    raised = False
    try:
        struct.iter_unpack("", b"")
    except struct.error:
        raised = True
    assert raised


def test_struct_class() -> None:
    s = struct.Struct(">BI")
    assert s.size == 5
    assert s.format == ">BI"
    packed: bytes = s.pack(7, 42)
    assert len(packed) == 5
    vals = s.unpack(packed)
    assert cast(int, vals[0]) == 7 and cast(int, vals[1]) == 42
    buf: bytearray = bytearray(7)
    s.pack_into(buf, 2, 9, 1000)
    again = s.unpack_from(buf, 2)
    assert cast(int, again[0]) == 9 and cast(int, again[1]) == 1000
    total: int = 0
    for rec in s.iter_unpack(packed + packed):
        total += cast(int, rec[1])
    assert total == 84
    raised: bool = False
    try:
        s.unpack(b"\x00")
    except struct.error:
        raised = True
    assert raised


def test_bytearray_buffers() -> None:
    ba: bytearray = bytearray(b"\x00\x00\x01\x00")
    assert cast(int, struct.unpack(">I", ba)[0]) == 256
    assert cast(int, struct.unpack_from(">H", ba, 2)[0]) == 256


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_pack_into, test_pack_into.__name__)
    registry.add_test_method(test_pack_into_error_messages, test_pack_into_error_messages.__name__)
    registry.add_test_method(test_iter_unpack, test_iter_unpack.__name__)
    registry.add_test_method(test_struct_class, test_struct_class.__name__)
    registry.add_test_method(test_bytearray_buffers, test_bytearray_buffers.__name__)

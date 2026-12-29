# natpy-test: kind=case expect=run
# summary: struct.pack/unpack/unpack_from/calcsize over the format-char subset
# exercises: runtime/python/natpy_stdlib/struct.py, 04-compiler-internals/cpp-glue.md

from __future__ import annotations
import struct
from typing import cast
from test_registry import ITestRegistry


# Every test below uses an explicit '<'/'>'/'!'/'=' prefix, never a bare
# no-prefix format string or '@' -- both of those select CPython's native
# *size and alignment* mode, which inserts interior padding between fields
# of differing width; this module deliberately treats a missing prefix (and
# '@') as plain native byte order with *no* padding (module docstring's
# "Scope" section), so a mixed-width no-prefix format would disagree with
# the real-CPython oracle this fixture is differential-tested against. '='
# has no such hazard (CPython defines it as standard size, no padding,
# native order), so it is safe to use freely.


# ---- calcsize ----

def test_calcsize() -> None:
    assert struct.calcsize("<b") == 1
    assert struct.calcsize(">H") == 2
    assert struct.calcsize("<iI") == 8
    assert struct.calcsize(">q") == 8
    assert struct.calcsize("<f") == 4
    assert struct.calcsize(">d") == 8
    assert struct.calcsize("<3B") == 3
    assert struct.calcsize("<10s") == 10
    assert struct.calcsize("<BIq") == 1 + 4 + 8
    assert struct.calcsize("=5s") == 5
    assert struct.calcsize("x") == 1
    assert struct.calcsize("<5x") == 5
    assert struct.calcsize("<") == 0
    assert struct.calcsize("<?") == 1


# ---- round-trip: unsigned integer codes, both endiannesses ----

def test_roundtrip_unsigned_ints() -> None:
    # `Q` (uint64) can only carry values NatPy's own `int` (a signed
    # int64_t) can represent -- the top half of the real uint64 range
    # (values with the sign bit set) has no NatPy `int` literal/variable
    # that could ever be passed to `pack` in the first place, so this
    # module's `Q` support is implicitly bounded by int64_t's positive
    # range. Documented in the module docstring's "Scope" section.
    packed_le: bytes = struct.pack("<BHILQ", 200, 60000, 4000000000, 4000000000, 9000000000000000000)
    values_le = struct.unpack("<BHILQ", packed_le)
    assert cast(int, values_le[0]) == 200
    assert cast(int, values_le[1]) == 60000
    assert cast(int, values_le[2]) == 4000000000
    assert cast(int, values_le[3]) == 4000000000
    assert cast(int, values_le[4]) == 9000000000000000000

    packed_be: bytes = struct.pack(">BHILQ", 200, 60000, 4000000000, 4000000000, 9000000000000000000)
    values_be = struct.unpack(">BHILQ", packed_be)
    assert cast(int, values_be[0]) == 200
    assert cast(int, values_be[1]) == 60000
    assert cast(int, values_be[2]) == 4000000000
    assert cast(int, values_be[3]) == 4000000000
    assert cast(int, values_be[4]) == 9000000000000000000

    assert not (packed_le == packed_be)


# ---- round-trip: signed integer codes (including negatives), both endiannesses ----

def test_roundtrip_signed_ints() -> None:
    packed_le: bytes = struct.pack("<bhilq", -100, -30000, -2000000000, -2000000000, -9000000000000000000)
    values_le = struct.unpack("<bhilq", packed_le)
    assert cast(int, values_le[0]) == -100
    assert cast(int, values_le[1]) == -30000
    assert cast(int, values_le[2]) == -2000000000
    assert cast(int, values_le[3]) == -2000000000
    assert cast(int, values_le[4]) == -9000000000000000000

    packed_be: bytes = struct.pack(">bhilq", -100, -30000, -2000000000, -2000000000, -9000000000000000000)
    values_be = struct.unpack(">bhilq", packed_be)
    assert cast(int, values_be[0]) == -100
    assert cast(int, values_be[1]) == -30000
    assert cast(int, values_be[2]) == -2000000000
    assert cast(int, values_be[3]) == -2000000000
    assert cast(int, values_be[4]) == -9000000000000000000


# ---- round-trip: float/double/bool, both endiannesses ----

def test_roundtrip_float_double_bool() -> None:
    packed_le: bytes = struct.pack("<fd??", 1.5, -2.25, True, False)
    values_le = struct.unpack("<fd??", packed_le)
    assert cast(float, values_le[0]) == 1.5
    assert cast(float, values_le[1]) == -2.25
    assert cast(bool, values_le[2]) == True
    assert cast(bool, values_le[3]) == False

    packed_be: bytes = struct.pack(">fd??", 1.5, -2.25, True, False)
    values_be = struct.unpack(">fd??", packed_be)
    assert cast(float, values_be[0]) == 1.5
    assert cast(float, values_be[1]) == -2.25
    assert cast(bool, values_be[2]) == True
    assert cast(bool, values_be[3]) == False

    assert not (packed_le == packed_be)


# ---- the 10s fixed-length-string special case ----

def test_fixed_string() -> None:
    packed: bytes = struct.pack(">10s", b"hi")
    assert len(packed) == 10
    assert (packed == b"hi\x00\x00\x00\x00\x00\x00\x00\x00")
    values = struct.unpack(">10s", packed)
    assert (cast(bytes, values[0]) == b"hi\x00\x00\x00\x00\x00\x00\x00\x00")

    # Overlong input is silently truncated to the field width, matching CPython.
    truncated: bytes = struct.pack(">3s", b"abcdef")
    assert (truncated == b"abc")


# ---- unpack_from: an offset into a larger buffer, and the wire-framing shape ----

def test_unpack_from() -> None:
    # Mirrors game/engine/net/framing.py's actual wire-framing usage:
    # a 1-byte tag followed by a big-endian 4-byte length, read out of a
    # larger receive buffer at a nonzero offset.
    header: bytes = struct.pack(">BI", 7, 42)
    assert len(header) == 5
    assert cast(int, struct.unpack_from(">B", header, 0)[0]) == 7
    assert cast(int, struct.unpack_from(">I", header, 1)[0]) == 42

    buf: bytearray = bytearray()
    buf.append(0)
    packed: bytes = struct.pack(">I", 12345)
    i: int = 0
    n: int = len(packed)
    while i < n:
        buf.append(packed[i])
        i += 1
    assert cast(int, struct.unpack_from(">I", bytes(buf), 1)[0]) == 12345


# ---- malformed format strings raise struct.error ----

def test_malformed_format_raises() -> None:
    raised_repeat_only: bool = False
    try:
        struct.calcsize("<3")
    except struct.error:
        raised_repeat_only = True
    assert raised_repeat_only

    raised_bad_char: bool = False
    try:
        struct.calcsize("<Z")
    except struct.error:
        raised_bad_char = True
    assert raised_bad_char

    raised_too_few_args: bool = False
    try:
        struct.pack("<I")
    except struct.error:
        raised_too_few_args = True
    assert raised_too_few_args

    raised_too_many_args: bool = False
    try:
        struct.pack("<I", 1, 2)
    except struct.error:
        raised_too_many_args = True
    assert raised_too_many_args

    raised_short_buffer: bool = False
    try:
        struct.unpack("<I", b"ab")
    except struct.error:
        raised_short_buffer = True
    assert raised_short_buffer


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_calcsize, test_calcsize.__name__)
    registry.add_test_method(test_roundtrip_unsigned_ints, test_roundtrip_unsigned_ints.__name__)
    registry.add_test_method(test_roundtrip_signed_ints, test_roundtrip_signed_ints.__name__)
    registry.add_test_method(test_roundtrip_float_double_bool, test_roundtrip_float_double_bool.__name__)
    registry.add_test_method(test_fixed_string, test_fixed_string.__name__)
    registry.add_test_method(test_unpack_from, test_unpack_from.__name__)
    registry.add_test_method(test_malformed_format_raises, test_malformed_format_raises.__name__)

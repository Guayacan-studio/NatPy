# natpy-test: kind=case expect=run
# summary: struct.pack checks every value, the string module's constants, and the text, parsing, formatting and
#   overflow errors of date, datetime and timedelta
# exercises: 05-stdlib/scope-triage.md

from __future__ import annotations

import struct
import string
from datetime import date, datetime, timedelta

from test_registry import ITestRegistry


def pack(fmt: str, v: object) -> None:
    try:
        print(fmt, struct.pack(fmt, v))
    except struct.error as e:
        print(fmt, "error", e)
    except OverflowError as e:
        print(fmt, "OverflowError", e)


def test_struct_pack_checks_values() -> None:
    for fmt in ["<b", "<B", "<h", "<H", "<i", "<I", "<l", "<L", "<q", "<Q"]:
        for v in [0, 1, -1, 127, 128, 255, 256, -128, -129, 32767, 32768, 65535, 65536, 2147483647, 2147483648, -32769,
                  4294967295, 4294967296, -2147483648, -2147483649]:
            pack(fmt, v)
        pack(fmt, 1.5)
        pack(fmt, "x")
        pack(fmt, True)
    for x in [1e40, -1e40, 3.4028234663852886e38, 3.4028235677973366e38, float("inf"), 1, True, "x", b"q"]:
        pack("<f", x)
        pack("<d", x)
    for s in ["ab", 5, b"ab", b"abcdef", bytearray(b"xy")]:
        pack("<4s", s)
    for t in [0, 1, "", "x"]:
        pack("<?", t)
    for fmt in ["<x", "<2H", "<3s2x", "<z", "<5"]:
        pack(fmt, 1)
    try:
        print(struct.pack("<HH", 1, 2, 3))
    except struct.error as e:
        print(e)
    for off in [0, 2, -1, -5]:
        try:
            print(struct.unpack_from("<H", b"abc", off)[0])
        except struct.error as e:
            print(e)
    try:
        print(len(struct.unpack("<H", b"a")))
    except struct.error as e:
        print(e)


def test_string_constants() -> None:
    for s in [string.ascii_letters, string.ascii_lowercase, string.ascii_uppercase, string.digits, string.hexdigits,
              string.octdigits, string.punctuation, string.whitespace, string.printable]:
        print(repr(s), len(s))


def iso(s: str) -> None:
    try:
        print(repr(datetime.fromisoformat(s)))
    except ValueError as e:
        print("ValueError", e)
    try:
        print(repr(date.fromisoformat(s)))
    except ValueError as e:
        print("ValueError", e)


def make(y: int, m: int, d: int, h: int = 0, mi: int = 0, s: int = 0, us: int = 0) -> None:
    try:
        print(repr(datetime(y, m, d, h, mi, s, us)))
    except ValueError as e:
        print("ValueError", e)


def test_datetime_text() -> None:
    d = date(2024, 2, 29)
    t = datetime(2024, 1, 2, 3, 4)
    print([d, date(2024, 3, 1)], repr(t), {"delta": timedelta(days=1, seconds=5)}, (d, 1), str(d), f"{d}", f"{t}")
    print([timedelta(0), timedelta(microseconds=-1), timedelta(days=-3, hours=2)], timedelta(1), -timedelta(1))
    print([datetime(2024, 1, 2), datetime(2024, 1, 2, 3, 4, 5), datetime(2024, 1, 2, 3, 4, 0, 7)])
    print(f"{d:%d.%m.%Y}", format(t, "%H:%M"), f"{t:%Y%%f}", "{:%B}".format(d), f"{d!r:>30}")
    print(datetime(2024, 1, 2, 3, 4, 5, 60).strftime("%f|%%f|%z|%Z|%H"), d.strftime("%f %j"))
    o: object = d
    print(o, repr(o), [o])
    for s in ["2024-01-02", "2024-1-2", "2024-02-30", "2024-01-02 03", "2024-01-02T03:04", "2024-01-02T03:04:05.5",
              "2024-01-02T03:04:05.123456", "2024-01-02T03:0", "2024-01-02T", "x", "", "2024-01-02T03:04:05."]:
        iso(s)
    print(date.fromisoformat("20240102"))
    make(0, 1, 1)
    make(2023, 13, 1)
    make(2023, 2, 30)
    make(2023, 2, 3, 24)
    make(2023, 2, 3, 2, 60)
    make(2023, 2, 3, 2, 6, 60)
    make(2023, 2, 3, 2, 6, 6, 1000000)


def test_datetime_overflow() -> None:
    try:
        print(date(9999, 12, 31) + timedelta(days=1))
    except OverflowError as e:
        print(e)
    try:
        print(date(1, 1, 1) - timedelta(days=1))
    except OverflowError as e:
        print(e)
    try:
        print(datetime(9999, 12, 31, 23) + timedelta(hours=1))
    except OverflowError as e:
        print(e)
    try:
        print(datetime(1, 1, 1) - timedelta(microseconds=1))
    except OverflowError as e:
        print(e)
    try:
        print(timedelta(1) * 10 ** 10)
    except OverflowError as e:
        print(e)
    try:
        print(timedelta(days=1e10))
    except OverflowError as e:
        print(e)
    try:
        print(date.fromordinal(0))
    except ValueError as e:
        print(e)
    print(date(9999, 12, 30) + timedelta(days=1), datetime(1, 1, 1) + timedelta(microseconds=1), timedelta(100000) * 1000)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_struct_pack_checks_values, test_struct_pack_checks_values.__name__)
    registry.add_test_method(test_string_constants, test_string_constants.__name__)
    registry.add_test_method(test_datetime_text, test_datetime_text.__name__)
    registry.add_test_method(test_datetime_overflow, test_datetime_overflow.__name__)

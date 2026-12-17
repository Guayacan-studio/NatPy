# natpy-test: kind=case expect=run
# summary: str.encode / bytes.decode over utf-8, ascii and latin-1 with every error handler, bytes(text, encoding), int.to_bytes / from_bytes / bit_length / bit_count, bytearray as a MutableSequence
# exercises: collections.md §8, builtins.md, strings.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import MutableSequence


def zero_out(seq: MutableSequence[int]) -> int:
    n: int = len(seq)
    seq.append(7)
    seq.insert(0, 9)
    last: int = seq.pop()
    for i in range(len(seq)):
        seq[i] = 0
    return n + last


# ---- str.encode ----

def test_str_encode() -> None:
    text: str = "héllo € \U0001f600"
    assert text.encode() == b"h\xc3\xa9llo \xe2\x82\xac \xf0\x9f\x98\x80"
    assert text.encode("utf-8") == text.encode("UTF8") == text.encode("utf_8") == text.encode("U8")
    assert "abc".encode("ascii") == b"abc" and "abc".encode("US-ASCII") == b"abc"
    assert "hé".encode("latin-1") == b"h\xe9" and "hé".encode("iso-8859-1") == b"h\xe9"
    assert "".encode() == b"" and "\x00\x7f".encode() == b"\x00\x7f"
    assert "hé€!".encode("ascii", "replace") == b"h??!"
    assert "hé€!".encode("ascii", "ignore") == b"h!"
    assert "hé€\U0001f600".encode("ascii", "backslashreplace") == b"h\\xe9\\u20ac\\U0001f600"
    assert "hé€".encode("ascii", "xmlcharrefreplace") == b"h&#233;&#8364;"
    assert "€".encode("latin-1", "replace") == b"?" and "aé€".encode("latin-1", "ignore") == b"a\xe9"
    assert bytes("hé", "utf-8") == b"h\xc3\xa9" and bytes("hé", "latin-1") == b"h\xe9"
    assert bytearray("hé", "utf-8") == bytearray(b"h\xc3\xa9") and bytes("€", "ascii", "replace") == b"?"
    try:
        "hé".encode("ascii")
        assert False
    except UnicodeEncodeError as e:
        assert str(e) == "'ascii' codec can't encode character '\\xe9' in position 1: ordinal not in range(128)"
    try:
        "a€€b".encode("ascii")
        assert False
    except UnicodeEncodeError as e:
        assert str(e) == "'ascii' codec can't encode characters in position 1-2: ordinal not in range(128)"
    try:
        "€".encode("latin-1")
        assert False
    except UnicodeEncodeError as e:
        assert str(e) == "'latin-1' codec can't encode character '\\u20ac' in position 0: ordinal not in range(256)"
    try:
        "x".encode("no-such-codec")
        assert False
    except LookupError as e:
        assert str(e) == "unknown encoding: no-such-codec"
    try:
        "€".encode("ascii", "no-such-handler")
        assert False
    except LookupError as e:
        assert str(e) == "unknown error handler name 'no-such-handler'"


# ---- bytes.decode ----

def test_bytes_decode() -> None:
    assert b"h\xc3\xa9llo \xe2\x82\xac \xf0\x9f\x98\x80".decode() == "héllo € \U0001f600"
    assert b"h\xe9".decode("latin-1") == "hé" and b"abc".decode("ascii") == "abc"
    assert b"".decode() == "" and bytearray(b"ab\xc3\xa9").decode("utf-8") == "abé"
    assert b"a\xffb".decode("utf-8", "replace") == "a�b" and b"a\xffb".decode("utf-8", "ignore") == "ab"
    assert b"a\xffb".decode("utf-8", "backslashreplace") == "a\\xffb"
    assert b"\xe2\x82".decode("utf-8", "replace") == "�" and b"\xe2\x28\xa1".decode("utf-8", "replace") == "�(�"
    assert b"\xf0\x9f\x98".decode("utf-8", "replace") == "�" and b"\xc0\x80".decode("utf-8", "replace") == "��"
    assert b"\xed\xa0\x80".decode("utf-8", "replace") == "���"
    assert b"h\xe9\x80".decode("ascii", "replace") == "h��" and b"h\xe9".decode("ascii", "ignore") == "h"
    assert b"\xff".decode("utf-8", "ignore") == "" and b"x\xc3".decode("utf-8", "ignore") == "x"
    try:
        b"ab\xffcd".decode()
        assert False
    except UnicodeDecodeError as e:
        assert str(e) == "'utf-8' codec can't decode byte 0xff in position 2: invalid start byte"
    try:
        b"\xe2\x28\xa1".decode()
        assert False
    except UnicodeDecodeError as e:
        assert str(e) == "'utf-8' codec can't decode byte 0xe2 in position 0: invalid continuation byte"
    try:
        b"ab\xe2\x82".decode()
        assert False
    except UnicodeDecodeError as e:
        assert str(e) == "'utf-8' codec can't decode bytes in position 2-3: unexpected end of data"
    try:
        b"\xf0\x9f\x28".decode()
        assert False
    except UnicodeDecodeError as e:
        assert str(e) == "'utf-8' codec can't decode bytes in position 0-1: invalid continuation byte"
    try:
        b"h\xe9".decode("ascii")
        assert False
    except UnicodeDecodeError as e:
        assert str(e) == "'ascii' codec can't decode byte 0xe9 in position 1: ordinal not in range(128)"
    try:
        b"x".decode("no-such-codec")
        assert False
    except LookupError as e:
        assert str(e) == "unknown encoding: no-such-codec"
    try:
        b"\xff".decode("utf-8", "no-such-handler")
        assert False
    except LookupError as e:
        assert str(e) == "unknown error handler name 'no-such-handler'"
    round_trip: str = "üñî 中文"
    assert round_trip.encode().decode() == round_trip and len(round_trip.encode()) == 13


# ---- int.to_bytes / from_bytes / bit_length / bit_count ----

def test_int_bytes_conversions() -> None:
    assert (258).to_bytes(2, "big") == b"\x01\x02" and (258).to_bytes(2, "little") == b"\x02\x01"
    assert (0).to_bytes(1) == b"\x00" and (255).to_bytes() == b"\xff" and (0).to_bytes(0, "big") == b""
    assert (1).to_bytes(4, "big") == b"\x00\x00\x00\x01" and (1).to_bytes(10, "little") == b"\x01" + bytes(9)
    assert (-1).to_bytes(2, "big", signed=True) == b"\xff\xff" and (-2).to_bytes(3, "little", signed=True) == b"\xfe\xff\xff"
    assert (-129).to_bytes(2, "big", signed=True) == b"\xff\x7f" and (127).to_bytes(1, "big", signed=True) == b"\x7f"
    assert (-1).to_bytes(12, "big", signed=True) == b"\xff" * 12 and (2 ** 62).to_bytes(9, "big") == b"\x00\x40" + bytes(7)
    assert int.from_bytes(b"\x01\x02", "big") == 258 and int.from_bytes(b"\x01\x02", "little") == 513
    assert int.from_bytes(b"", "big") == 0 and int.from_bytes(b"\xff\xff", "big", signed=True) == -1
    assert int.from_bytes(b"\xff\x7f", "big", signed=True) == -129 and int.from_bytes(b"\x80", "little", signed=True) == -128
    assert int.from_bytes(b"\xff\xff") == 65535 and int.from_bytes(bytearray(b"\x01\x00")) == 256
    assert int.from_bytes([1, 2, 3], "big") == 66051 and int.from_bytes(b"\x00\x00\x00\x00\x00\x00\x00\x00\x05", "big") == 5
    assert int.from_bytes(b"\xff" * 12, "big", signed=True) == -1
    value: int = 123456789
    assert int.from_bytes(value.to_bytes(8, "big"), "big") == value
    assert int.from_bytes(value.to_bytes(5, "little"), "little") == value
    assert (0).bit_length() == 0 and (1).bit_length() == 1 and (255).bit_length() == 8 and (256).bit_length() == 9
    assert (-5).bit_length() == 3 and (2 ** 62).bit_length() == 63 and value.bit_length() == 27
    assert (0).bit_count() == 0 and (255).bit_count() == 8 and (-7).bit_count() == 3 and value.bit_count() == 16
    for bad_length in [1, 2]:
        try:
            (70000).to_bytes(bad_length, "big")
            assert False
        except OverflowError as e:
            assert str(e) == "int too big to convert"
    try:
        (-1).to_bytes(2, "big")
        assert False
    except OverflowError as e:
        assert str(e) == "can't convert negative int to unsigned"
    try:
        (128).to_bytes(1, "big", signed=True)
        assert False
    except OverflowError:
        pass
    try:
        (1).to_bytes(2, "middle")
        assert False
    except ValueError as e:
        assert str(e) == "byteorder must be either 'little' or 'big'"
    try:
        (1).to_bytes(-1, "big")
        assert False
    except ValueError as e:
        assert str(e) == "length argument must be non-negative"
    try:
        int.from_bytes(b"\x01", "sideways")
        assert False
    except ValueError:
        pass


# ---- bytearray as a MutableSequence ----

def test_bytearray_mutable_sequence() -> None:
    data: bytearray = bytearray(b"\x01\x02\x03")
    assert zero_out(data) == 10 and data == bytearray(4) and len(data) == 4
    as_seq: MutableSequence[int] = bytearray(b"ab")
    as_seq.extend([1, 2])
    as_seq.reverse()
    assert len(as_seq) == 4 and as_seq[0] == 2 and as_seq[3] == 97
    del as_seq[0]
    as_seq.remove(98)
    assert list(as_seq) == [1, 97]
    as_seq.clear()
    assert len(as_seq) == 0
    try:
        as_seq.append(256)
        assert False
    except ValueError:
        pass
    obj: object = bytearray(b"x")
    assert isinstance(obj, bytearray) and not isinstance(obj, bytes)


# ---- aliases, keyword forms and handler/codec combinations ----

def test_codec_aliases() -> None:
    sample: str = "h\xe9"
    for alias in ("utf", "cp65001", "utf 8", "UTF-8", "utf_8", "U8", "Utf8", "utf--8", " utf-8"):
        assert sample.encode(alias) == b"h\xc3\xa9"
        assert b"h\xc3\xa9".decode(alias) == sample
    for alias in ("latin", "l1", "8859", "cp819", "iso8859_1", "Latin1", "latin_1", "ISO-8859-1", "iso_8859_1",
                  "iso-ir-100", "IBM819", "csisolatin1", "iso8859", "latin  1"):
        assert sample.encode(alias) == b"h\xe9"
        assert b"h\xe9".decode(alias) == sample
    for alias in ("646", "us-ascii", "US_ASCII", "ANSI_X3.4-1968", "cp367", "iso646-us", "us", "ASCII"):
        assert "abc".encode(alias) == b"abc"
        assert b"abc".decode(alias) == "abc"
    assert bytes("abc", "646") == b"abc" and bytearray("abc", "l1") == bytearray(b"abc")


def test_codec_keyword_forms() -> None:
    assert "h\xe9\u20ac".encode(encoding="ascii", errors="replace") == b"h??"
    assert "h\xe9".encode(errors="strict") == b"h\xc3\xa9"
    assert "h\xe9".encode(encoding="latin-1") == b"h\xe9"
    assert b"h\xffi".decode(encoding="ascii", errors="replace") == "h\ufffdi"
    assert b"h\xffi".decode(errors="ignore") == "hi"
    assert b"h\xe9".decode(encoding="latin-1") == "h\xe9"
    assert bytes("h\xe9", encoding="latin-1") == b"h\xe9"
    assert bytes("h\u20ac", "ascii", errors="ignore") == b"h"
    assert bytes(source="h\xe9", encoding="utf-8", errors="strict") == b"h\xc3\xa9"
    assert bytearray("h\xe9", encoding="latin-1") == bytearray(b"h\xe9")


def test_decode_handlers_per_codec() -> None:
    raw: bytes = b"a\xffb"
    assert raw.decode("ascii", "backslashreplace") == "a\\xffb" and raw.decode("ascii", "ignore") == "ab"
    assert raw.decode("ascii", "replace") == "a\ufffdb"
    assert raw.decode("latin-1", "backslashreplace") == "a\xffb" and raw.decode("latin-1", "ignore") == "a\xffb"
    assert raw.decode("latin-1", "xmlcharrefreplace") == "a\xffb" and raw.decode("latin-1", "strict") == "a\xffb"
    assert raw.decode("utf-8", "backslashreplace") == "a\\xffb"
    # A handler is only consulted on an error: an unknown name is harmless for clean input.
    assert b"ok".decode("ascii", "no-such-handler") == "ok" and "ok".encode("ascii", "no-such-handler") == b"ok"
    for codec in ("ascii", "utf-8"):
        try:
            raw.decode(codec, "xmlcharrefreplace")
            assert False
        except TypeError as e:
            assert str(e) == "don't know how to handle UnicodeDecodeError in error callback"
    try:
        raw.decode("ascii", "no-such-handler")
        assert False
    except LookupError as e:
        assert str(e) == "unknown error handler name 'no-such-handler'"
    try:
        raw.decode("no-such-codec")
        assert False
    except LookupError as e:
        assert str(e) == "unknown encoding: no-such-codec"


def test_latin1_encode_handlers() -> None:
    text: str = "a\u20acb\U0001f600"
    assert text.encode("latin-1", "backslashreplace") == b"a\\u20acb\\U0001f600"
    assert text.encode("latin-1", "xmlcharrefreplace") == b"a&#8364;b&#128512;"
    assert text.encode("latin-1", "replace") == b"a?b?" and text.encode("latin-1", "ignore") == b"ab"
    assert "\xe9\u20ac".encode("latin-1", "backslashreplace") == b"\xe9\\u20ac"
    assert "\xe9\u20ac".encode("ascii", "backslashreplace") == b"\\xe9\\u20ac"
    assert "\xe9\u20ac".encode("ascii", "xmlcharrefreplace") == b"&#233;&#8364;"
    try:
        text.encode("latin-1", "strict")
        assert False
    except UnicodeEncodeError as e:
        assert str(e) == "'latin-1' codec can't encode character '\\u20ac' in position 1: ordinal not in range(256)"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_str_encode, test_str_encode.__name__)
    registry.add_test_method(test_bytes_decode, test_bytes_decode.__name__)
    registry.add_test_method(test_int_bytes_conversions, test_int_bytes_conversions.__name__)
    registry.add_test_method(test_bytearray_mutable_sequence, test_bytearray_mutable_sequence.__name__)
    registry.add_test_method(test_codec_aliases, test_codec_aliases.__name__)
    registry.add_test_method(test_codec_keyword_forms, test_codec_keyword_forms.__name__)
    registry.add_test_method(test_decode_handlers_per_codec, test_decode_handlers_per_codec.__name__)
    registry.add_test_method(test_latin1_encode_handlers, test_latin1_encode_handlers.__name__)

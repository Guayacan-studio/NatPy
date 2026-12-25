# natpy-test: kind=case expect=run
# summary: array, struct, binascii, base64, html and urllib.parse at their edges -- refused arguments, digits just
#   outside a range, padding of every length, pad bytes and byte orders, and URLs without the parts others have
# exercises: 05-stdlib/modules.md's `array`, `struct`, `binascii`, `base64`, `html` and `urllib.parse` rows

from __future__ import annotations
import base64
import binascii
import html
import struct
from array import array
from collections.abc import Iterable, MutableSequence
from typing import Callable, SupportsIndex
from urllib.parse import (
    parse_qsl, unquote, unquote_to_bytes, urldefrag, urlencode, urljoin, urlparse, urlsplit, urlunparse, urlunsplit,
)
from test_registry import ITestRegistry


class _At(SupportsIndex):
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __index__(self) -> int:
        return self.n


def _error(run: Callable[[], object | None]) -> str:
    try:
        run()
    except binascii.Error as e:
        return "binascii.Error: " + str(e)
    except struct.error as e:
        return "struct.error: " + str(e)
    except ValueError as e:
        return "ValueError: " + str(e)
    except TypeError as e:
        return "TypeError: " + str(e)
    except IndexError as e:
        return "IndexError: " + str(e)
    except AssertionError as e:
        return "AssertionError: " + str(e)
    except MemoryError:
        return "MemoryError"
    return "nothing"


def test_array() -> None:
    assert _error(lambda: array[int]("ii", [1])).startswith("TypeError: array() argument 1 must be a unicode character")
    assert _error(lambda: array[int]("z", [1])).startswith("ValueError: bad typecode")
    a: array[int] = array("i", bytearray(struct.pack("=3i", 1, 2, 3)))
    m: MutableSequence[int] = a
    m[_At(0)] = 9
    m.insert(_At(1), 8)
    a.insert(_At(-1), 7)
    assert list(a) == [9, 8, 2, 7, 3] and m[_At(1)] == 8 and m[-1] == 3 and list(m[1:3]) == [8, 2] and a.pop(_At(0)) == 9
    del m[_At(0)]
    assert list(a) == [2, 7, 3] and _error(lambda: m[5]).startswith("IndexError") and _error(lambda: m[-9]).startswith("IndexError")
    assert _error(lambda: _store(a, -9)).startswith("IndexError") and _error(lambda: _drop(a, -9)).startswith("IndexError")
    assert _error(lambda: _assign(m, [1])).startswith("TypeError: can only assign array")
    assert _error(lambda: _extend(a, array("h", [1]))).startswith("TypeError: can only extend with array of same kind")
    assert _error(lambda: a * (1 << 61)) == "MemoryError" and _error(lambda: _repeat(a, 1 << 61)) == "MemoryError"
    assert a != array("i", [2, 7, 4]) and a == array("h", [2, 7, 3])
    text: object = "x"
    raw: Iterable[int] = bytearray(struct.pack("=2i", 5, 6))
    assert list(array("i", raw)) == [5, 6]
    assert a.count(7) == 1 and _error(lambda: _put(m, -9)).startswith("IndexError")
    assert _error(lambda: a.index(99)).startswith("ValueError: array.index(x): x not in array")
    assert text not in a and [x for x in iter(iter(a))] == [2, 7, 3]


def _store(a: array[int], i: int) -> None:
    a[i] = 0


def _put(m: MutableSequence[int], i: int) -> None:
    m[i] = 0


def _drop(a: array[int], i: int) -> None:
    del a[i]


def _assign(m: MutableSequence[int], values: list[int]) -> None:
    m[0:1] = values


def _extend(a: array[int], b: array[int]) -> None:
    a += b


def _repeat(a: array[int], n: int) -> None:
    a *= n


def test_struct() -> None:
    assert struct.pack("! H", 258) == b"\x01\x02" and struct.pack("@B", 1) == b"\x01" and struct.pack("", ) == b""
    assert struct.pack("<2x B 0x3s", 7, b"ab") == b"\x00\x00\x07ab\x00" and struct.unpack("<xBx", b"\x09\x08\x07") == (8,)
    assert struct.pack("=h", 1) == struct.pack("h", 1) and struct.pack(">d", 1.0) == b"\x3f\xf0" + b"\x00" * 6
    assert struct.pack("<h?d", True, False, True) == b"\x01\x00\x00" + struct.pack("<d", 1.0) and struct.calcsize(">qd") == 16
    assert struct.pack("<hf", False, False) == b"\x00" * 6 and struct.pack("<2s", b"abc") == b"ab"
    for fmt in ("y", "3", "2 h y"):
        print(fmt, _error(_packed(fmt)))


def _packed(fmt: str) -> Callable[[], object | None]:
    return lambda: struct.pack(fmt, 1)


def test_binascii() -> None:
    assert binascii.b2a_hex(b"\x1f") == b"1f" and binascii.a2b_hex("1F") == b"\x1f"
    for text in ("0/", "g0", "`0", ":0", "@0", "0"):
        assert _error(_unhex(text)).startswith("binascii.Error"), text
    assert _error(lambda: binascii.a2b_base64("\u00e9")) == "ValueError: string argument should contain only ASCII characters"
    assert binascii.a2b_base64(b"YW{J:j") == b"abc"
    for data in (b"=", b"Y=", b"YW==Y", b"YWJj=", b"YW=J", b"Y{", b"YWJj", b"YW==", b"YW=", b"Y===", b"YW===", b"YWJ=YWJj"):
        print(data, _error(_strict(data)), _error(_lenient(data)))


def _unhex(text: str) -> Callable[[], object | None]:
    return lambda: binascii.unhexlify(text)


def _strict(data: bytes) -> Callable[[], object | None]:
    return lambda: binascii.a2b_base64(data, strict_mode=True)


def _lenient(data: bytes) -> Callable[[], object | None]:
    return lambda: binascii.a2b_base64(data)


def test_base64() -> None:
    assert base64.standard_b64decode("YWJj") == b"abc" and base64.b64encode(b"\xfb\xff", altchars=b"-_") == b"-_8="
    assert _error(lambda: base64.b64encode(b"a", altchars=b"-")).startswith("AssertionError")
    assert _error(lambda: base64.b32decode("MZXW6===", map01=b"IL")).startswith("AssertionError")
    for n in range(12):
        data: bytes = bytes(range(n))
        assert base64.b32decode(base64.b32encode(data)) == data and base64.b32hexdecode(base64.b32hexencode(data)) == data
    for text in ("A=======", "AAA=====", "AAAAA===", "AAAAAAA=", "AA======", "AAAAAA==", "========", "MFRG", "M1======", "AAAA===="):
        print(text, _error(_b32(text)))
    for text in ("/0", ":0", "@0", "G0", "ab", "AB"):
        print(text, _error(_b16(text)))


def _b32(text: str) -> Callable[[], object | None]:
    return lambda: base64.b32decode(text)


def _b16(text: str) -> Callable[[], object | None]:
    return lambda: base64.b16decode(text)


def test_html() -> None:
    for text in ("&#", "&#/;", "&#65", "&#65 b", "&#x;", "&#xg;", "&#x41g", "&#X41;", "&#x/", "&" + "a" * 40 + ";", "&", "&;",
                 "&amp" + "x" * 40, "&notit;", "&lt", "&#x110000;", "&#0;", "&#x80;", "&#1;"):
        print(ascii(text), ascii(html.unescape(text)))


def test_query_strings() -> None:
    assert unquote("%4g%g4%4") == "%4g%g4%4" and unquote_to_bytes("%/0%@0%:a%`a") == b"%/0%@0%:a%`a" and unquote("%4a%4A") == "JJ"
    assert urlencode({"a": "\u00e9"}, encoding="latin-1") == "a=%E9" and urlencode({"a": "\u20ac"}, encoding="ascii", errors="replace") == "a=%3F"
    assert _error(lambda: parse_qsl("a=1", separator="")) == "ValueError: Separator must be of type string or bytes."
    assert _error(lambda: parse_qsl("a=1&b=2", max_num_fields=1)) == "ValueError: Max number of fields exceeded"
    assert len(parse_qsl("a=1&b=2", max_num_fields=2)) == 2 and parse_qsl("&a=1") == [("a", "1")]
    assert _error(lambda: parse_qsl("a=1&&b=2", strict_parsing=True)).startswith("ValueError: bad query field")


def test_urls() -> None:
    p = urlparse("http://me@host:80/a;b/c;d?e#f")
    assert p.username == "me" and p.password is None and p.hostname == "host" and p.port == 80 and p.params == "d"
    assert p.geturl() == "http://me@host:80/a;b/c;d?e#f" and urlparse("http://h/a;b/c").params == ""
    assert urlparse("http://h/abc").params == "" and urlparse("a;b", scheme="http").params == "b"
    q = urlsplit("http://me:pw@Host/a")
    assert q.username == "me" and q.password == "pw" and q.hostname == "host" and q.port is None
    assert urldefrag("http://h/a").geturl() == "http://h/a" and urldefrag("http://h/a#b").geturl() == "http://h/a#b"
    for port in ("x", "\u0661", "99999", "0", ""):
        print(ascii(port), _error(_port("http://h:" + port + "/")))
    assert _error(lambda: urlsplit("http://[::1/a")) == _error(lambda: urlsplit("http://::1]/a")) == "ValueError: Invalid IPv6 URL"
    assert urlsplit("ht~tp://h/a").scheme == "" and urlsplit("\u00e9:a").scheme == "" and urlsplit("1a:b").scheme == ""
    for url in ("//h/a", "////a", "file:///a", "http:", "http:a", "x:/a", "mailto:a@b", "http://h", "?q", "#f", "http:/a", "a//b"):
        print(url, urlunsplit(urlsplit(url)), urlunparse(urlparse(url)))
    for base in ("http://h/a/b?q#f", "/a/b", "a", "http://h", "mailto:x@y", "x:/a", "file:///a/b"):
        for url in ("c", "../c", "/c", "//o/c", "?z", "#g", ".", "..", "", "x:c", "http:c", "./", "c/../../../d", ";p", "mailto:z", "//"):
            print(base, url, urljoin(base, url))


def _port(url: str) -> Callable[[], object | None]:
    return lambda: urlsplit(url).port


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_array, test_array.__name__)
    registry.add_test_method(test_struct, test_struct.__name__)
    registry.add_test_method(test_binascii, test_binascii.__name__)
    registry.add_test_method(test_base64, test_base64.__name__)
    registry.add_test_method(test_html, test_html.__name__)
    registry.add_test_method(test_query_strings, test_query_strings.__name__)
    registry.add_test_method(test_urls, test_urls.__name__)

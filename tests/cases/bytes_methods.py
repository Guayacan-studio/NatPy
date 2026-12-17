# natpy-test: kind=case expect=run
# summary: the CPython method surface of bytes/bytearray -- search, affix tests, split/strip/replace/join, case and predicates, justification, translate, hex/fromhex, bytes % formatting
# exercises: collections.md §8, builtins.md, unions.md §2, strings.md §8

from __future__ import annotations
from test_registry import ITestRegistry


# ---- search ----

def test_bytes_search() -> None:
    data: bytes = b"abcabcab"
    assert data.find(b"ab") == 0 and data.find(b"ab", 1) == 3 and data.find(b"ab", 7) == -1
    assert data.find(b"ca") == 2 and data.find(b"zz") == -1
    assert data.find(97) == 0 and data.find(99, 3) == 5 and data.find(100) == -1
    assert data.rfind(b"ab") == 6 and data.rfind(b"ab", 0, 7) == 3 and data.rfind(97) == 6
    assert data.find(b"") == 0 and data.find(b"", 8) == 8 and data.find(b"", 9) == -1
    assert data.rfind(b"") == 8 and data.rfind(b"", 0, 3) == 3
    assert data.find(b"c", -3) == 5 and data.find(b"c", -100) == 2 and data.find(b"c", 0, -3) == 2
    assert data.find(b"c", 0, -6) == -1 and data.find(b"a", 5, 2) == -1
    assert data.count(b"ab") == 3 and data.count(97) == 3 and data.count(b"abc") == 2
    assert data.count(b"") == 9 and data.count(b"", 5) == 4 and data.count(b"", 20) == 0
    assert data.count(b"a", 1) == 2 and data.count(b"a", -3) == 1 and data.count(b"aa") == 0
    assert data.count(b"bb") == 0 and b"aaaa".count(b"aa") == 2
    assert data.index(b"ca") == 2 and data.rindex(b"ab") == 6 and data.index(99, 3) == 5
    assert data.rindex(98, 0, 5) == 4
    try:
        data.index(b"zz")
        assert False
    except ValueError:
        pass
    try:
        data.rindex(100)
        assert False
    except ValueError:
        pass
    try:
        data.find(256)
        assert False
    except ValueError:
        pass
    ba: bytearray = bytearray(b"hello world")
    assert ba.find(b"o") == 4 and ba.rfind(b"o") == 7 and ba.count(b"l") == 3 and ba.index(b"w") == 6
    assert ba.find(bytearray(b"wor")) == 6 and ba.find(111, 5) == 7
    assert 104 in ba and b"lo w" in ba and b"xyz" not in ba


def test_bytes_affix_tests() -> None:
    data: bytes = b"hello world"
    assert data.startswith(b"hello") and not data.startswith(b"world") and data.startswith(b"")
    assert data.endswith(b"world") and not data.endswith(b"hello") and data.endswith(b"")
    assert data.startswith(b"world", 6) and data.startswith(b"lo", 3, 5) and not data.startswith(b"lo", 3, 4)
    assert data.endswith(b"hello", 0, 5) and not data.endswith(b"o w", 0, -3)
    assert data.startswith((b"x", b"he")) and not data.startswith((b"x", b"y"))
    assert data.endswith((b"ld", b"zz")) and not data.endswith((b"a", b"b"))
    assert data.startswith(b"", 11) and not data.startswith(b"", 12)
    assert data.startswith(bytearray(b"he")) and bytearray(b"hello").endswith(b"llo")
    assert data.removeprefix(b"hello ") == b"world" and data.removeprefix(b"nope") == data
    assert data.removesuffix(b" world") == b"hello" and data.removesuffix(b"") == data
    assert bytearray(b"abc").removeprefix(b"a") == bytearray(b"bc")


# ---- split / strip / replace / join ----

def test_bytes_split_family() -> None:
    assert b"a,b,,c".split(b",") == [b"a", b"b", b"", b"c"]
    assert b"a,b,,c".split(b",", 2) == [b"a", b"b", b",c"]
    assert b"a,b,,c".split(b",", 0) == [b"a,b,,c"]
    assert b"".split(b",") == [b""] and b",".split(b",") == [b"", b""]
    assert b"abcabc".split(b"bc") == [b"a", b"a", b""]
    assert b"  a  b \t c\n".split() == [b"a", b"b", b"c"]
    assert b"  a  b  ".split(None, 1) == [b"a", b"b  "]
    assert b"   ".split() == [] and b"".split() == []
    assert b"a,b,,c".rsplit(b",") == [b"a", b"b", b"", b"c"]
    assert b"a,b,,c".rsplit(b",", 2) == [b"a,b", b"", b"c"]
    assert b"  a  b  c ".rsplit(None, 1) == [b"  a  b", b"c"]
    assert b"a  b".rsplit() == [b"a", b"b"] and b"abcabc".rsplit(b"bc", 1) == [b"abca", b""]
    assert b"a\nb\r\nc\rd".splitlines() == [b"a", b"b", b"c", b"d"]
    assert b"a\nb\r\nc\r".splitlines(True) == [b"a\n", b"b\r\n", b"c\r"]
    assert b"".splitlines() == [] and b"\n".splitlines() == [b""] and b"x".splitlines() == [b"x"]
    assert b"key=value=x".partition(b"=") == (b"key", b"=", b"value=x")
    assert b"key=value=x".rpartition(b"=") == (b"key=value", b"=", b"x")
    assert b"nokey".partition(b"=") == (b"nokey", b"", b"")
    assert b"nokey".rpartition(b"=") == (b"", b"", b"nokey")
    try:
        b"abc".split(b"")
        assert False
    except ValueError:
        pass
    try:
        b"abc".partition(b"")
        assert False
    except ValueError:
        pass
    parts: list[bytearray] = bytearray(b"a b c").split()
    assert len(parts) == 3 and parts[2] == bytearray(b"c")
    head, sep, tail = bytearray(b"x-y").partition(b"-")
    assert head == bytearray(b"x") and sep == bytearray(b"-") and tail == bytearray(b"y")


def test_bytes_strip_replace_join() -> None:
    assert b"  hi \n".strip() == b"hi" and b"  hi \n".lstrip() == b"hi \n" and b"  hi \n".rstrip() == b"  hi"
    assert b"xxhixx".strip(b"x") == b"hi" and b"xyhiyx".strip(b"xy") == b"hi"
    assert b"xxhixx".lstrip(b"x") == b"hixx" and b"xxhixx".rstrip(b"x") == b"xxhi"
    assert b"   ".strip() == b"" and b"".strip() == b"" and b"abc".strip(b"") == b"abc"
    assert b"aaa".replace(b"a", b"bb") == b"bbbbbb" and b"aaa".replace(b"a", b"b", 2) == b"bba"
    assert b"abc".replace(b"", b"-") == b"-a-b-c-" and b"abc".replace(b"", b"-", 2) == b"-a-bc"
    assert b"abc".replace(b"x", b"y") == b"abc" and b"aaa".replace(b"aa", b"b") == b"ba"
    assert b"abc".replace(b"b", b"") == b"ac" and b"abc".replace(b"a", b"z", 0) == b"abc"
    assert b",".join([b"a", b"b", b"c"]) == b"a,b,c" and b"".join([b"x", b"y"]) == b"xy"
    assert b",".join([]) == b"" and b",".join([b"only"]) == b"only"
    assert b"-".join([bytearray(b"a"), b"b"]) == b"a-b"
    words: list[bytes] = [b"x", b"y"]
    assert b"::".join(words) == b"x::y"
    assert bytearray(b"  a ").strip() == bytearray(b"a") and bytearray(b",").join([b"1", b"2"]) == bytearray(b"1,2")
    assert bytearray(b"aXb").replace(b"X", b"--") == bytearray(b"a--b")


# ---- case, predicates, justification, translate ----

def test_bytes_case_and_predicates() -> None:
    mixed: bytes = b"Hello, World 42\xe9"
    assert mixed.upper() == b"HELLO, WORLD 42\xe9" and mixed.lower() == b"hello, world 42\xe9"
    assert mixed.swapcase() == b"hELLO, wORLD 42\xe9" and b"hELLO wORLD".capitalize() == b"Hello world"
    assert b"hello world-x's".title() == b"Hello World-X'S" and b"".upper() == b""
    assert b"abc123".isalnum() and not b"abc 123".isalnum() and not b"".isalnum()
    assert b"abc".isalpha() and not b"abc1".isalpha() and not b"".isalpha()
    assert b"123".isdigit() and not b"12a".isdigit() and not b"".isdigit()
    assert b"abc".islower() and not b"aBc".islower() and not b"123".islower() and b"a1".islower()
    assert b"ABC".isupper() and not b"AbC".isupper() and not b"".isupper()
    assert b" \t\r\n\x0b\x0c".isspace() and not b" a".isspace() and not b"".isspace()
    assert b"Hello World".istitle() and not b"Hello world".istitle() and not b"".istitle()
    assert b"ascii".isascii() and not b"\xe9".isascii() and b"".isascii()
    assert bytearray(b"abc").upper() == bytearray(b"ABC") and bytearray(b"AbC").swapcase() == bytearray(b"aBc")
    assert bytearray(b"ab cd").title() == bytearray(b"Ab Cd") and bytearray(b"ab").isalpha()


def test_bytes_justify_and_translate() -> None:
    assert b"ab".center(6) == b"  ab  " and b"ab".center(5) == b"  ab " and b"ab".center(7, b"*") == b"***ab**"
    assert b"abc".center(2) == b"abc" and b"ab".ljust(5, b".") == b"ab..." and b"ab".rjust(5) == b"   ab"
    assert b"42".zfill(5) == b"00042" and b"-42".zfill(5) == b"-0042" and b"+7".zfill(4) == b"+007"
    assert b"abc".zfill(2) == b"abc" and b"".zfill(3) == b"000"
    assert b"a\tbc\td".expandtabs() == b"a       bc      d" and b"a\tb".expandtabs(4) == b"a   b"
    assert b"ab\tc\nd\te".expandtabs(4) == b"ab  c\nd   e" and b"a\tb".expandtabs(0) == b"ab"
    assert bytearray(b"ab").center(4) == bytearray(b" ab ") and bytearray(b"7").zfill(3) == bytearray(b"007")
    table: bytes = bytes.maketrans(b"abc", b"xyz")
    assert len(table) == 256 and table[97] == 120 and table[100] == 100
    assert b"aabbcc-d".translate(table) == b"xxyyzz-d"
    assert b"hello".translate(None, b"l") == b"heo" and b"hello".translate(table, b"h") == b"ello"
    assert b"hello".translate(None) == b"hello"
    assert bytearray(b"abc").translate(table) == bytearray(b"xyz")
    try:
        b"abc".translate(b"short")
        assert False
    except ValueError:
        pass
    try:
        bytes.maketrans(b"ab", b"x")
        assert False
    except ValueError:
        pass


# ---- hex / fromhex ----

def test_bytes_hex_and_fromhex() -> None:
    data: bytes = b"\x00\x01\xab\xff"
    assert data.hex() == "0001abff" and b"".hex() == ""
    assert data.hex(":") == "00:01:ab:ff" and data.hex("-", 2) == "0001-abff" and data.hex(":", -2) == "0001:abff"
    assert b"\x01\x02\x03".hex(":", 2) == "01:0203" and b"\x01\x02\x03".hex(":", -2) == "0102:03"
    assert b"\x01\x02\x03".hex(b"|") == "01|02|03" and b"\x01\x02".hex(":", 5) == "0102"
    assert bytearray(b"\xde\xad").hex() == "dead" and bytearray(b"\xde\xad").hex(" ") == "de ad"
    assert bytes.fromhex("0001abff") == data and bytes.fromhex("00 01\tab\nff") == data and bytes.fromhex("") == b""
    assert bytes.fromhex("DEadBEef") == b"\xde\xad\xbe\xef" and bytearray.fromhex("4142") == bytearray(b"AB")
    for bad in ["0", "zz", "0g", "00 0", "abc", "00 zz"]:
        try:
            bytes.fromhex(bad)
            assert False
        except ValueError as e:
            assert "hexadecimal" in str(e)
    try:
        bytes.fromhex("zz")
    except ValueError as e:
        assert str(e) == "non-hexadecimal number found in fromhex() arg at position 0"
    try:
        bytes.fromhex("0g")
    except ValueError as e:
        assert str(e) == "non-hexadecimal number found in fromhex() arg at position 1"
    try:
        bytes.fromhex("00 0")
    except ValueError as e:
        assert str(e) == "fromhex() arg must contain an even number of hexadecimal digits"
    try:
        b"ab".hex("ab")
        assert False
    except ValueError as e:
        assert str(e) == "sep must be length 1."


# ---- bytes % formatting ----

def test_bytes_percent_formatting() -> None:
    assert b"%d items" % 3 == b"3 items" and b"%s-%s" % (b"a", b"b") == b"a-b"
    assert b"%b|%b" % (b"x", bytearray(b"y")) == b"x|y" and b"%5s|%-5s|" % (b"ab", b"cd") == b"   ab|cd   |"
    assert b"%.2s" % b"abcdef" == b"ab" and b"%c%c" % (65, b"z") == b"Az"
    assert b"%05d|%+d|% d" % (42, 5, 7) == b"00042|+5| 7" and b"%x %X %o %#x" % (255, 255, 8, 255) == b"ff FF 10 0xff"
    assert b"%i %u" % (-3, 4) == b"-3 4" and b"%5.1f|%e|%g" % (3.14159, 1500.0, 0.5) == b"  3.1|1.500000e+03|0.5"
    assert b"100%%" % () == b"100%" and b"%r|%a" % (b"q", b"q") == b"b'q'|b'q'"
    assert b"%d" % 3.9 == b"3" and b"%*d|%-*d|" % (4, 7, 3, 1) == b"   7|1  |"
    assert bytearray(b"%d") % 9 == bytearray(b"9") and b"" % () == b""
    try:
        b"%s" % "text"
        assert False
    except TypeError:
        pass
    try:
        b"%d %d" % 1
        assert False
    except TypeError:
        pass
    try:
        b"%d" % (1, 2)
        assert False
    except TypeError:
        pass
    try:
        b"%y" % 1
        assert False
    except ValueError:
        pass
    try:
        b"%c" % 300
        assert False
    except OverflowError:
        pass


# ---- repr, ordering and equality against object ----

def test_bytes_repr_equality_and_object() -> None:
    assert repr(b"\x00\x1f \x7f\x80\xff") == "b'\\x00\\x1f \\x7f\\x80\\xff'"
    assert repr(b"it's") == 'b"it\'s"' and repr(b'say "hi"') == "b'say \"hi\"'" and repr(b"\t\n\r\\") == "b'\\t\\n\\r\\\\'"
    assert repr(bytearray(b"a'b\"")) == "bytearray(b'a\\'b\"')"
    as_object: object = b"abc"
    other_object: object = 5
    assert (b"abc" == as_object) and not (b"abd" == as_object) and not (b"abc" == other_object)
    assert b"abc" != other_object and bytearray(b"abc") != other_object and bytearray(b"abc") == as_object
    same: object = bytearray(b"abc")
    assert b"abc" == same
    big: bytes = bytes(range(256)) * 4
    assert len(big.hex()) == 2048 and len(repr(big)) > 1024 and big.count(0) == 4 and big.find(255) == 255


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_bytes_search, test_bytes_search.__name__)
    registry.add_test_method(test_bytes_affix_tests, test_bytes_affix_tests.__name__)
    registry.add_test_method(test_bytes_split_family, test_bytes_split_family.__name__)
    registry.add_test_method(test_bytes_strip_replace_join, test_bytes_strip_replace_join.__name__)
    registry.add_test_method(test_bytes_case_and_predicates, test_bytes_case_and_predicates.__name__)
    registry.add_test_method(test_bytes_justify_and_translate, test_bytes_justify_and_translate.__name__)
    registry.add_test_method(test_bytes_hex_and_fromhex, test_bytes_hex_and_fromhex.__name__)
    registry.add_test_method(test_bytes_percent_formatting, test_bytes_percent_formatting.__name__)
    registry.add_test_method(test_bytes_repr_equality_and_object, test_bytes_repr_equality_and_object.__name__)

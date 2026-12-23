# natpy-test: kind=case expect=run
# summary: the ~30 stdlib-Python str methods (scope-triage.md's "str methods" row) --
#   case conversion, classification, search/replace, split/join/partition, padding/stripping
# exercises: 05-stdlib/scope-triage.md, 02-runtime-library/strings.md §5

from __future__ import annotations
from test_registry import ITestRegistry


# `list[T]` has no `__eq__` (scope-triage.md's list row; unlike `str`/`tuple`,
# structural list equality isn't implemented), so `list == list` compares by
# identity and is never useful here -- compare contents explicitly instead.
def list_eq(a: list[str], b: list[str]) -> bool:
    if len(a) != len(b):
        return False
    i: int = 0
    while i < len(a):
        if a[i] != b[i]:
            return False
        i += 1
    return True


# ---- search: find / rfind / index / rindex / count (multi-codepoint needles) ----

def test_find_rfind() -> None:
    s: str = "abracadabra"
    assert s.find("a") == 0
    assert s.find("bra") == 1
    assert s.find("bra", 2) == 8
    assert s.find("z") == -1
    assert s.find("") == 0
    assert s.find("", 3) == 3
    assert s.rfind("a") == 10
    assert s.rfind("bra") == 8
    assert s.rfind("bra", 0, 8) == 1
    assert s.rfind("z") == -1
    assert "".find("") == 0
    assert "".find("x") == -1


def test_index_rindex() -> None:
    s: str = "hello world"
    assert s.index("world") == 6
    assert s.rindex("o") == 7
    threw: bool = False
    try:
        s.index("xyz")
    except ValueError:
        threw = True
    assert threw

    threw = False
    try:
        s.rindex("xyz")
    except ValueError:
        threw = True
    assert threw

    # Unicode: multi-byte codepoints, position must be codepoint-addressed.
    long_unicode: str = ""
    build_i: int = 0
    while build_i < 10:
        long_unicode = long_unicode + "é"
        build_i += 1
    assert long_unicode.index("é") == 0
    assert long_unicode.count("é") == 10
    assert long_unicode.find("éé") == 0
    assert long_unicode.rfind("éé") == 8


def test_count_multichar() -> None:
    assert "aaaa".count("aa") == 2  # non-overlapping
    assert "banana".count("ana") == 1
    assert "banana".count("a") == 3
    assert "".count("") == 1
    assert "abc".count("") == 4


# ---- startswith / endswith ----

def test_startswith_endswith() -> None:
    assert "hello world".startswith("hello")
    assert not "hello world".startswith("world")
    assert "hello world".endswith("world")
    assert not "hello world".endswith("hello")
    assert "x".startswith("")
    assert "".startswith("")
    assert not "hi".startswith("hello")


# ---- case conversion ----

def test_case_conversion() -> None:
    assert "Hello World".upper() == "HELLO WORLD"
    assert "Hello World".lower() == "hello world"
    assert "Hello World".swapcase() == "hELLO wORLD"
    assert "hello world".capitalize() == "Hello world"
    assert "HELLO WORLD".capitalize() == "Hello world"
    assert "".capitalize() == ""
    assert "hello world".title() == "Hello World"
    assert "they're bill's friends.".title() == "They'Re Bill'S Friends."
    assert "HELLO".casefold() == "hello"


# ---- classification ----

def test_classification() -> None:
    assert "hello".isalpha()
    assert not "hello1".isalpha()
    assert not "".isalpha()

    assert "12345".isdigit()
    assert not "123a".isdigit()
    assert not "".isdigit()
    assert "12345".isnumeric()
    assert "12345".isdecimal()

    assert "abc123".isalnum()
    assert not "abc 123".isalnum()
    assert not "".isalnum()

    assert "   \t\n".isspace()
    assert not "  a ".isspace()
    assert not "".isspace()

    assert "HELLO".isupper()
    assert not "Hello".isupper()
    assert not "123".isupper()
    assert "hello".islower()
    assert not "Hello".islower()
    assert not "123".islower()

    assert "Hello World".istitle()
    assert not "Hello world".istitle()
    assert not "HELLO".istitle()
    assert not "".istitle()

    assert "hello".isascii()
    assert not "héllo".isascii()
    assert "".isascii()

    assert "hello world!".isprintable()
    assert not "hello\nworld".isprintable()
    assert "".isprintable()

    assert "abc_123".isidentifier()
    assert "_private".isidentifier()
    assert not "123abc".isidentifier()
    assert not "".isidentifier()
    assert not "has space".isidentifier()


# ---- replace / removeprefix / removesuffix ----

def test_replace() -> None:
    assert "hello world".replace("o", "0") == "hell0 w0rld"
    assert "hello world".replace("o", "0", 1) == "hell0 world"
    assert "aaa".replace("a", "bb") == "bbbbbb"
    assert "abc".replace("", "-") == "-a-b-c-"
    assert "abc".replace("", "-", 2) == "-a-bc"
    assert "hello".replace("xyz", "abc") == "hello"


def test_removeprefix_removesuffix() -> None:
    assert "hello world".removeprefix("hello ") == "world"
    assert "hello world".removeprefix("xyz") == "hello world"
    assert "hello world".removesuffix(" world") == "hello"
    assert "hello world".removesuffix("xyz") == "hello world"
    assert "hello".removeprefix("") == "hello"
    assert "hello".removesuffix("") == "hello"


# ---- padding / justification ----

def test_padding() -> None:
    assert "42".zfill(5) == "00042"
    assert "-42".zfill(5) == "-0042"
    assert "+42".zfill(5) == "+0042"
    assert "12345".zfill(3) == "12345"
    assert "42".ljust(5) == "42   "
    assert "42".ljust(5, "*") == "42***"
    assert "42".rjust(5) == "   42"
    assert "42".rjust(5, "*") == "***42"
    assert "hi".ljust(1) == "hi"
    assert "hi".center(6) == "  hi  "
    assert "hi".center(7) == "   hi  "
    assert "hi".center(7, "-") == "---hi--"
    assert "hi".center(1) == "hi"


def test_expandtabs() -> None:
    assert "a\tb".expandtabs() == "a       b"
    assert "a\tb".expandtabs(4) == "a   b"
    assert "ab\tcd\tef".expandtabs(4) == "ab  cd  ef"
    assert "\t".expandtabs(0) == ""


# ---- stripping ----

def test_strip() -> None:
    assert "  hello  ".strip() == "hello"
    assert "  hello  ".lstrip() == "hello  "
    assert "  hello  ".rstrip() == "  hello"
    assert "xxhelloxx".strip("x") == "hello"
    assert "xxhelloxx".lstrip("x") == "helloxx"
    assert "xxhelloxx".rstrip("x") == "xxhello"
    assert "xyxyhelloxyxy".strip("xy") == "hello"
    assert "   ".strip() == ""
    assert "hello".strip("x") == "hello"
    assert "\t\nhello\n\t".strip() == "hello"


# ---- split / rsplit / splitlines ----

def test_split_whitespace() -> None:
    assert list_eq("hello world  foo".split(), ["hello", "world", "foo"])
    assert list_eq("  hello world  ".split(), ["hello", "world"])
    assert len("".split()) == 0
    assert len("   ".split()) == 0
    assert list_eq("a b c d".split(None, 2), ["a", "b", "c d"])
    assert list_eq(" a  b  c ".rsplit(None, 1), [" a  b", "c"])
    assert list_eq(" a  b  c ".rsplit(), ["a", "b", "c"])
    assert list_eq("a b c".rsplit(None, 0), ["a b c"])
    assert list_eq("   a".rsplit(None, 1), ["a"])
    assert len("   ".rsplit(None, 1)) == 0


def test_split_sep() -> None:
    assert list_eq("a,b,c".split(","), ["a", "b", "c"])
    assert list_eq("a,,b".split(","), ["a", "", "b"])
    assert list_eq(",a,".split(","), ["", "a", ""])
    assert list_eq("a,b,c".split(",", 1), ["a", "b,c"])
    assert list_eq("a,b,c".rsplit(",", 1), ["a,b", "c"])
    assert list_eq("a::b::c".split("::"), ["a", "b", "c"])
    assert list_eq("abc".split(","), ["abc"])


def test_splitlines() -> None:
    assert list_eq("line1\nline2\nline3".splitlines(), ["line1", "line2", "line3"])
    assert list_eq("line1\r\nline2\rline3".splitlines(), ["line1", "line2", "line3"])
    assert list_eq("line1\nline2\n".splitlines(), ["line1", "line2"])
    assert list_eq("line1\nline2".splitlines(True), ["line1\n", "line2"])
    assert list_eq("line1\r\nline2".splitlines(True), ["line1\r\n", "line2"])
    assert len("".splitlines()) == 0
    assert list_eq("noeol".splitlines(), ["noeol"])


# ---- join / partition / rpartition ----

def test_join() -> None:
    assert ",".join(["a", "b", "c"]) == "a,b,c"
    assert "".join(["a", "b", "c"]) == "abc"
    parts: list[str] = []
    assert ",".join(parts) == ""
    assert ",".join(["solo"]) == "solo"
    assert "-".join("abc") == "a-b-c"  # str is Iterable[str] of codepoints


def test_partition() -> None:
    assert "hello=world".partition("=") == ("hello", "=", "world")
    assert "hello".partition("=") == ("hello", "", "")
    assert "a=b=c".partition("=") == ("a", "=", "b=c")
    assert "a=b=c".rpartition("=") == ("a=b", "=", "c")
    assert "hello".rpartition("=") == ("", "", "hello")


# ---- repetition ----

def test_repetition() -> None:
    for n in range(-1, 70):
        k = max(n, 0)
        for piece in ["a", "ab", "\u00f1", "a\u4e2d", "\U0001f600x", "a text longer than a few bytes "]:
            r = piece * n
            assert len(r) == len(piece) * k and r.count(piece) == k and n * piece == r
            if k > 0:
                assert r[-1] == piece[-1] and r.startswith(piece)
    assert "" * (1 << 62) == ""
    s = "\u00e9-"
    s *= 3
    assert s == "\u00e9-\u00e9-\u00e9-" and len(s) == 6
    message = ""
    try:
        s * (1 << 62)
    except OverflowError as e:
        message = str(e)
    assert message == "repeated string is too long"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_find_rfind, test_find_rfind.__name__)
    registry.add_test_method(test_index_rindex, test_index_rindex.__name__)
    registry.add_test_method(test_count_multichar, test_count_multichar.__name__)
    registry.add_test_method(test_startswith_endswith, test_startswith_endswith.__name__)
    registry.add_test_method(test_case_conversion, test_case_conversion.__name__)
    registry.add_test_method(test_classification, test_classification.__name__)
    registry.add_test_method(test_replace, test_replace.__name__)
    registry.add_test_method(test_removeprefix_removesuffix, test_removeprefix_removesuffix.__name__)
    registry.add_test_method(test_padding, test_padding.__name__)
    registry.add_test_method(test_expandtabs, test_expandtabs.__name__)
    registry.add_test_method(test_strip, test_strip.__name__)
    registry.add_test_method(test_split_whitespace, test_split_whitespace.__name__)
    registry.add_test_method(test_split_sep, test_split_sep.__name__)
    registry.add_test_method(test_splitlines, test_splitlines.__name__)
    registry.add_test_method(test_join, test_join.__name__)
    registry.add_test_method(test_partition, test_partition.__name__)
    registry.add_test_method(test_repetition, test_repetition.__name__)

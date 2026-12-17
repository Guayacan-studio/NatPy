# natpy-test: kind=case expect=run
# summary: the str methods that build a result piece by piece (replace, ljust/rjust/center/zfill, expandtabs, format,
#   the container reprs) do it in one pass; each used to copy the whole accumulated string for every piece, so a 200 KB
#   text or a 300 000-wide pad cost tens of GB of copying; str + str keeps the codepoint count of a long result
# exercises: 02-runtime-library/strings.md
from __future__ import annotations
from test_registry import ITestRegistry


def test_replace_semantics() -> None:
    assert "banana".replace("a", "o") == "bonono"
    assert "banana".replace("an", "") == "ba"
    assert "banana".replace("a", "AA", 2) == "bAAnAAna"
    assert "banana".replace("a", "o", 0) == "banana"
    assert "banana".replace("x", "o") == "banana"
    assert "aaa".replace("aa", "b") == "ba"
    assert "".replace("a", "b") == ""
    assert "abc".replace("", "-") == "-a-b-c-"
    assert "abc".replace("", "-", 2) == "-a-bc"
    assert "ñandú·ñu".replace("ñ", "n") == "nandú·nu"
    assert "ñandú".replace("ú", "中文") == "ñand中文"
    assert len("ñandú".replace("ú", "中文")) == 6
    assert "a.b.c".replace(".", "..") == "a..b..c"
    assert "xyz".replace("xyz", "") == ""


def test_replace_on_a_long_text() -> None:
    text = "abcdefghij" * 20000
    out = text.replace("e", "XY")
    assert len(out) == 220000
    assert out.count("XY") == 20000
    assert out[:8] == "abcdXYfg"
    wide = ("é·" * 100000).replace("·", "中")
    assert len(wide) == 200000
    assert wide[-2:] == "é中"
    assert text.replace("zz", "q") == text


def test_justify_semantics() -> None:
    assert "ab".ljust(5) == "ab   "
    assert "ab".rjust(5) == "   ab"
    assert "ab".center(5) == "  ab "
    assert "ab".center(5, "*") == "**ab*"
    assert "ab".center(6, "*") == "**ab**"
    assert "ab".ljust(1) == "ab"
    assert "ab".ljust(5, "é") == "abééé"
    assert len("ab".ljust(5, "é")) == 5
    assert "-42".zfill(6) == "-00042"
    assert "+7".zfill(4) == "+007"
    assert "42".zfill(1) == "42"
    assert "".zfill(3) == "000"


def test_justify_to_a_huge_width() -> None:
    assert len("x".rjust(300000)) == 300000
    assert "x".ljust(300000, "·")[-1] == "·"
    assert len("x".center(300001, "中")) == 300001
    assert "7".zfill(300000)[:3] == "000"
    assert len("-7".zfill(300000)) == 300000


def test_expandtabs_semantics() -> None:
    assert "a\tb".expandtabs() == "a       b"
    assert "a\tb".expandtabs(4) == "a   b"
    assert "ab\tc\td".expandtabs(4) == "ab  c   d"
    assert "a\tb".expandtabs(0) == "ab"
    assert "a\nb\tc".expandtabs(4) == "a\nb   c"
    assert "ñ\tb".expandtabs(4) == "ñ   b"


def test_expandtabs_on_a_long_text() -> None:
    assert len(("\t" * 50000).expandtabs()) == 400000
    assert len(("ab\tc\n" * 40000).expandtabs(4)) == 40000 * 6


def test_format_template_semantics() -> None:
    template = "{} and {1}"
    fmt = "{0}-{0}-{{}}-{1:>3}"
    assert fmt.format("a", "b") == "a-a-{}-  b"
    assert "x{}y".format(5) == "x5y"
    assert "é{}ñ".format("中") == "é中ñ"
    assert "{:>{w}}".format("a", w=3) == "  a"
    assert "{{}}".format() == "{}"
    assert template.find("and") == 3


def test_format_on_a_long_template() -> None:
    template = "ab" * 100000 + "{}" + "cd" * 100000
    out = template.format(7)
    assert len(out) == 400001
    assert out[200000] == "7"
    assert out[-2:] == "cd"


def test_container_reprs() -> None:
    assert repr([1, "a", None]) == "[1, 'a', None]"
    assert repr([]) == "[]"
    assert repr((1,)) == "(1,)"
    assert repr((1, 2)) == "(1, 2)"
    assert repr(()) == "()"
    assert repr({1: "a", 2: "b"}) in ("{1: 'a', 2: 'b'}", "{2: 'b', 1: 'a'}")
    assert repr({}) == "{}"
    assert repr({"k": [1, 2]}) == "{'k': [1, 2]}"
    assert repr({3}) == "{3}"
    assert repr(frozenset({3})) == "frozenset({3})"
    assert repr(["ñ", "中"]) == "['ñ', '中']"


def test_long_container_reprs() -> None:
    xs = [i for i in range(300000)]
    text = repr(xs)
    assert text[:12] == "[0, 1, 2, 3,"
    assert text[-7:] == "299999]"
    assert text.count(", ") == 299999
    d = {i: i for i in range(100000)}
    assert len(repr(d)) > 100000
    assert len(repr(tuple(xs))) == len(text)


def test_add_keeps_the_codepoint_count_in_a_loop() -> None:
    acc = ""
    for i in range(2000):
        acc += "ñ·"
        acc = acc + "x"
    assert len(acc) == 2000 * 3
    assert acc[2999] == "x"
    assert acc[-3:] == "ñ·x"
    assert acc.count("ñ") == 2000


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_replace_semantics, test_replace_semantics.__name__)
    registry.add_test_method(test_replace_on_a_long_text, test_replace_on_a_long_text.__name__)
    registry.add_test_method(test_justify_semantics, test_justify_semantics.__name__)
    registry.add_test_method(test_justify_to_a_huge_width, test_justify_to_a_huge_width.__name__)
    registry.add_test_method(test_expandtabs_semantics, test_expandtabs_semantics.__name__)
    registry.add_test_method(test_expandtabs_on_a_long_text, test_expandtabs_on_a_long_text.__name__)
    registry.add_test_method(test_format_template_semantics, test_format_template_semantics.__name__)
    registry.add_test_method(test_format_on_a_long_template, test_format_on_a_long_template.__name__)
    registry.add_test_method(test_container_reprs, test_container_reprs.__name__)
    registry.add_test_method(test_long_container_reprs, test_long_container_reprs.__name__)
    registry.add_test_method(test_add_keeps_the_codepoint_count_in_a_loop, test_add_keeps_the_codepoint_count_in_a_loop.__name__)

# natpy-test: kind=case expect=run
# summary: `str` searching, stripping and splitting at every boundary: empty operands, slice bounds, limits, text of
#   one to four bytes per codepoint, and each line boundary of `splitlines`.
# exercises: 05-stdlib/scope-triage.md, 02-runtime-library/strings.md

from __future__ import annotations

from test_registry import ITestRegistry

TEXTS: list[str] = ["", "a", " ", "abcabc", " a  b  c ", "ñandú ñu", "日本\u3000語 日本", "a😀b😀", "\u00a0x\u2003",
                    "aaaa", "--a--b--", "\t\x1c x \x1f\n"]
SUBS: list[str] = ["a", "b", "abc", " ", "ñ", "日本", "😀", "--", "aa", "zz", "\u3000"]


def test_searching() -> None:
    out: list[str] = []
    for text in TEXTS:
        for sub in SUBS + [""]:
            row = [text.find(sub), text.rfind(sub), text.count(sub), text.find(sub, 1), text.rfind(sub, 1, 4),
                   text.find(sub, -3), text.rfind(sub, -4, -1), text.find(sub, 2, 1), text.find(sub, 50)]
            flags = [text.startswith(sub), text.endswith(sub), sub in text]
            out.append(f"{text!r} {sub!r} {row} {flags}")
    print("\n".join(out))
    try:
        "abc".index("z")
        assert False
    except ValueError as e:
        assert str(e) == "substring not found"
    assert "añoaño".index("o", 3) == 5 and "añoaño".rindex("a") == 3


def test_replacing() -> None:
    out: list[str] = []
    for text in TEXTS:
        for sub in SUBS + [""]:
            out.append(repr([text.replace(sub, "ü"), text.replace(sub, ""), text.replace(sub, "xy", 1), text.replace(sub, "q", 0)]))
    print("\n".join(out))
    assert len("a😀b😀".replace("😀", "日本")) == 6 and "ñaña".replace("ñ", "n")[2] == "n"


def test_stripping() -> None:
    out: list[str] = []
    for text in TEXTS:
        out.append(repr([text.strip(), text.lstrip(), text.rstrip()]))
        for chars in ["a", "-", " ab", "ñú", "日", "😀a", ""]:
            out.append(repr([text.strip(chars), text.lstrip(chars), text.rstrip(chars)]))
    print("\n".join(out))
    assert len(" ñ ".strip()) == 1 and " ñu ".strip()[1] == "u"


def test_splitting() -> None:
    out: list[str] = []
    for text in TEXTS:
        for limit in [-1, 0, 1, 2]:
            out.append(repr([text.split(None, limit), text.rsplit(None, limit)]))
            for sep in SUBS:
                out.append(repr([text.split(sep, limit), text.rsplit(sep, limit)]))
    print("\n".join(out))
    for make in [0, 1]:
        try:
            print("a".split("") if make == 0 else "a".rsplit("", 1))
            assert False
        except ValueError as e:
            assert str(e) == "empty separator"
    assert "aaa".rsplit("aa") == ["a", ""] and "aaa".split("aa") == ["", "a"]
    assert "ab ñu 日本".split()[2][1] == "本"


def test_line_boundaries() -> None:
    breaks = ["\n", "\r", "\r\n", "\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029", "\x1f", "\u00a0", "â"]
    for br in breaks:
        for text in ["a" + br + "ñ", br, "a" + br, br + br + "b", "\r" + br]:
            print(repr(text.splitlines()), repr(text.splitlines(True)))
    assert "".splitlines() == []


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_searching, test_searching.__name__)
    registry.add_test_method(test_replacing, test_replacing.__name__)
    registry.add_test_method(test_stripping, test_stripping.__name__)
    registry.add_test_method(test_splitting, test_splitting.__name__)
    registry.add_test_method(test_line_boundaries, test_line_boundaries.__name__)

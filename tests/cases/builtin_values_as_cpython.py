# natpy-test: kind=case expect=run
# summary: small behaviors of the builtins: ranges equal as sequences, & | ^ of bools, str methods with a tuple or
#   bounds, number parsing of Unicode text, identifiers, fromkeys, Path's repr and error texts
# exercises: 05-stdlib/builtins.md, 02-runtime-library/strings.md

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path, PurePath, PurePosixPath

from test_registry import ITestRegistry


def bad(f: str) -> None:
    try:
        print(f, float(f))
    except ValueError as e:
        print(e)
    try:
        print(f, int(f))
    except ValueError as e:
        print(e)


def flags(a: bool, b: bool) -> None:
    c = a & b
    d = a | b
    e = a ^ b
    print(c, d, e, a & b | a, [a & b], a & 1, a << 1, not a ^ b, f"{a | b}")
    a &= b
    d ^= True
    print(a, d)
    if a | b:
        print("any")
    fs = [a, b]
    fs[0] |= True
    print(fs, sum([a ^ b, True]))


def test_builtin_values_as_cpython() -> None:
    print(range(10, 0, -3) == range(10, -1, -3), range(0) == range(5, 5), range(3) == range(0, 3, 2), range(3) != range(4))
    print(range(1, 2, 5) == range(1, 2, 9), hash(range(0)) == hash(range(5, 5)), hash(range(1, 2)) == hash(range(1, 2, 7)))
    print(len({range(3), range(0, 3), range(0)}), {range(2): "a"}[range(0, 2)])
    o: object = range(3)
    p: object = range(0, 3, 1)
    print(o == p, hash(o) == hash(p), [range(2)] == [range(0, 2)])
    r = range(0, 10, 3)
    print(r.index(6), r.count(6), r.count(5), range(5, 0, -2).index(1))
    try:
        print(r.index(5))
    except ValueError as e:
        print(e)
    flags(True, False)
    flags(True, True)
    for s in ["", "b", "x"]:
        try:
            print("abc".partition(s), "abc".rpartition(s))
        except ValueError as e:
            print(e)
    for f in ["ab", "", "-", "é"]:
        try:
            print("a".center(4, f), "a".ljust(3, f), "a".rjust(3, f), "abc".center(1, f))
        except TypeError as e:
            print(e)
    for c in ["a", "é", "ab", "", "\U0001F600"]:
        try:
            print(ord(c))
        except TypeError as e:
            print(e)
    for n in [97, 0x10FFFF, 0x110000, -1]:
        try:
            print(repr(chr(n)))
        except ValueError as e:
            print(e)
    for t in ["0x1p3", "nan(1)", "nan", "-inf", "Infinity", "1e5", " 1.5 ", "1_0.5", "_1", "1__0", "٣", "\xa01.5\xa0", "१२",
              "\u20034\u2003", "\x1c7\x1f", "1 2", "é", "", " ", "+", "1.", ".5", "- 1", "0X1", "infinit", "1e"]:
        bad(t)
    print(int("\u0661\u0662", 8), int(" -0x1F ", 16), int("१", 0))
    for w in ["é", "añ", "1é", "_", "a1", "a-b", "", "℘", "·a", "a·", "ª", "x\u0301", "\u0301x", "中文", "a b", "Ⅷ"]:
        print(w, w.isidentifier())
    x = "hello world"
    print(x.startswith("hello"), x.startswith(("x", "he")), x.startswith("wor", 6), x.startswith("wor", 6, 8), x.endswith(("ld", "z")))
    print(x.endswith("hello", 0, 5), x.endswith("lo", 0, -6), x.startswith(()), x.startswith("", 20), x.startswith("", 11))
    ps = ("a", "h")
    vt: tuple[str, ...] = ("q", "wor")
    print(x.startswith(ps), x.startswith(vt, 6), "éa".startswith("a", 1), [w for w in ["ab", "cd"] if w.startswith(("a", "b"))])
    print(x.count("o"), x.count("o", 5), x.count("o", 5, 7), x.count("", 2, 4), x.count("l", -3), "ééé".count("é", 1), "é".count(""))
    d = dict.fromkeys(["a", "b", "a"], 0)
    d["a"] += 2
    print(sorted(d.items()), len(dict.fromkeys([3, 1, 3])), dict.fromkeys("x"))
    od = OrderedDict.fromkeys("banana", 1)
    print(list(od), list(OrderedDict.fromkeys([3, 1, 3])))
    o2 = OrderedDict([("z", 1), ("a", 2)])
    print(o2, list(o2.items()), OrderedDict(zip("ab", [1, 2])))
    print((1.5).is_integer(), (2.0).is_integer(), float("inf").is_integer(), (-0.0).is_integer(), (3).is_integer())
    print(Path("a/b").as_posix(), repr(Path("a/b")), [Path("x")], PurePath("a"), repr(PurePosixPath("a'b")), {"p": Path(".")})
    try:
        print(0 ** -1)
    except ZeroDivisionError as e:
        print(e)
    try:
        print(list(zip([1], [1, 2], strict=True)))
    except ValueError as e:
        print(e)
    try:
        print(list(zip([1, 3], [1], strict=True)))
    except ValueError as e:
        print(e)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_builtin_values_as_cpython, test_builtin_values_as_cpython.__name__)

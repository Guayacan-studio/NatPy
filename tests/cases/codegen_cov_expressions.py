# natpy-test: kind=case expect=run
# summary: expressions in every form their C++ takes: membership in displays, comparisons of tuples, sets and values of
#   different kinds, truth of every type, functions and methods used as values, `isinstance` against every container,
#   numbers of mixed kinds in `max`, `divmod`, `round` and `pow`, f-strings with conversions and nested specs, `%` on
#   text and bytes, folds and `join` over generator expressions, copies, constructors of containers and raised calls
# exercises: 03-semantics/operators-dunders.md, 03-semantics/functions-and-calls.md, 02-runtime-library/strings.md,
#   01-type-system/value-vs-reference.md, 02-runtime-library/exceptions.md
from __future__ import annotations

import copy
import math
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from enum import Enum, IntEnum, StrEnum

from natpy import value_type
from test_registry import ITestRegistry

log: list[str] = []


def seen(n: int) -> int:
    log.append(str(n))
    return n


class Tone(Enum):
    LOW = 1
    HIGH = 2


class Rank(IntEnum):
    ONE = 1
    TWO = 2


class Word(StrEnum):
    A = "a"
    B = "b"


@value_type
@dataclass(frozen=True)
class Pt:
    x: int
    y: float

    def moved(self, by: int) -> Pt:
        return Pt(self.x + by, self.y)

    def __bool__(self) -> bool:
        return self.x != 0

    def __add__(self, k: int) -> int:
        return self.x + k


@dataclass
class Node:
    v: int
    kids: list[Node]
    at: Pt
    tags: dict[str, set[int]]
    pair: tuple[int, list[int]]


class Num:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def __abs__(self) -> int:
        return abs(self.v)

    def __round__(self, n: int | None = None) -> int:
        return self.v * 10 + (n if n is not None else 0)

    def __reversed__(self) -> Iterator[int]:
        return iter([self.v, 0])

    def __len__(self) -> int:
        return self.v

    def __contains__(self, k: int) -> bool:
        return k == self.v

    def __trunc__(self) -> int:
        return self.v

    def __floor__(self) -> int:
        return self.v - 1

    def __ceil__(self) -> int:
        return self.v + 1

    def __call__(self, k: int) -> int:
        return self.v * k

    def scaled(self, k: int, *, plus: int = 0) -> int:
        return self.v * k + plus

    def times(self, k: int) -> int:
        return self.v * k

    @staticmethod
    def of(v: int) -> Num:
        return Num(v)

    @classmethod
    def zero(cls) -> Num:
        return cls(0)


def inc(n: int) -> int:
    return n + 1


def dec(n: int) -> int:
    return n - 1


def quiet(n: int) -> None:
    log.append(f"quiet{n}")


def apply(f: Callable[[int], int], n: int = 5) -> int:
    return f(n)


def run(f: Callable[[int], None]) -> None:
    f(3)


def membership(n: int, s: str, m: int | None, b: bool, f: float, t: Tone) -> list[bool]:
    return [n in (1, 2, 3), n not in [4, 5], n in {6, 7}, s in ("a", "b"), s in {"x"}, s not in ["a"], n in (n, 9),
            m in (None, 1), b in (True,), f in (1.5, 2.5), t in (Tone.LOW, Tone.HIGH), t in Tone, n in range(3), n in (),
            seen(n) in (1, 2), n in Num(1), (n, s) in [(1, "a")], n in {1: 2}, s in "abc", 97 in b"abc", n in (True, False),
            Rank.ONE in (1, 2), Word.A in ("a", "z"), n in (9223372036854775807, 1)]


def comparisons(a: list[int], xs: set[int], ys: set[int], o: object | None, n: Num | None) -> list[bool]:
    t = (1, "a")
    u = (1, "a")
    return [t == u, t != (2, "a"), t < (1, "b"), (1, 2) == (1, 2), ((1, 2), "x") == ((1, 2), "x"), xs < ys, xs <= ys,
            xs > ys, xs >= ys, xs == ys, a < [9], a >= [1], a == [1, 2], "a" < "b" < "c", 1 < seen(2) <= 2, True is True,
            Tone.LOW is Tone.LOW, Tone.LOW is not Tone.HIGH, Tone.LOW == Tone.HIGH, o is None, o is not None, n is None,
            n is n, Rank.ONE == 1, Rank.TWO > Rank.ONE, Word.A == "a", 1 == 1.0, 2 > 1.5, b"a" < b"b", o == 3, o != "x",
            inc is inc, inc == dec, None is None]


def truths(xs: list[int], n: Num | None, p: Pt, o: object | None, t: tuple[int, ...], f: float | None, g: Iterable[int]) -> list[bool]:
    out = [not xs, bool(xs), not n, not p, bool(p), not o, not t, not f, bool(g), not (xs and n), not (xs or n), not "",
           bool("a"), not 0.0, not b"", bool((1,)), not {}, bool({1}), not None, not Tone.LOW, bool(inc), not (1 < 2)]
    if n and p:
        out.append(True)
    while not xs:
        xs = [1]
    out.append(True if f else False)
    return out


def values(n: Num, p: Pt) -> list[object]:
    m = n.times
    s = Num.of
    z = Num.zero
    q = p.moved
    run(quiet)
    run(lambda v: quiet(v + 1))
    fs: list[Callable[[int], int]] = [inc, dec, n, lambda v: v * 3]
    table = {"i": inc, "d": dec}
    choice = inc if n.v > 1 else dec
    either: Callable[[int], int] | None = None
    either = either or dec
    return [m(2), s(4).v, z().v, q(1).x, apply(inc), apply(n), apply(math.floor, 7), apply(abs, -4),
            [f(2) for f in fs], table["i"](1), choice(1), either(1), sorted([3, 1], key=dec),
            apply(n.scaled), apply(lambda v: v), n(4)]


def kinds(o: object | None) -> str:
    names: list[str] = []
    if isinstance(o, bool):
        names.append("bool")
    if isinstance(o, int):
        names.append("int")
    if isinstance(o, (float, str)):
        names.append("float-str")
    if isinstance(o, tuple):
        names.append("tuple")
    if isinstance(o, bytes):
        names.append("bytes")
    if isinstance(o, Num):
        names.append(f"num{o.v}")
    if isinstance(o, Pt):
        names.append(f"pt{o.x}")
    if isinstance(o, Tone):
        names.append(f"tone{o.value}")
    return "+".join(names) or "none"


def known(n: int, r: Rank, w: Word, p: Pt, m: Num | None, xs: list[int], q: Sequence[int]) -> list[bool]:
    return [isinstance(n, int), isinstance(n, str), isinstance(n, bool), isinstance(r, int), isinstance(w, str),
            isinstance(p, Pt), isinstance(p, Num), isinstance(m, Num), isinstance(xs, list),
            isinstance(xs, (dict, list)), isinstance(q, str), isinstance(True, (int, float)),
            isinstance(m, (Num, Pt)), isinstance(None, Num)]


def numbers(a: int, b: float, c: bool) -> list[object]:
    q, r = divmod(a, 3)
    fq, fr = divmod(b, 2)
    return [max(b, 0.5), min(a, b, 9), max(1, 2, a), max(b, c), min([a, 3]), max([], default=4), q, r, fq, fr, round(b), round(b, 1),
            round(a, -1), round(Num(2)), round(Num(2), 3), abs(Num(-3)), abs(-2.5), pow(a, 2), pow(a, 2, 5), pow(2, 0.5) > 1.4,
            pow(b, 2), a ** 2, a ** -1, 2 ** a, b // 2, b % 2, -a // 2, -a % 3, ~a, +a, -c, a & c, c | False, c ^ c, a << 2, a >> 1,
            math.trunc(Num(4)), math.floor(Num(4)), math.ceil(Num(4)), math.trunc(b), int(b), float(a), int("7"), int(c), bool(a),
            sum([a, 2]), sum([0.5, b]), a / 2, 7 // a, c + c, c * 3, len(Num(5))]


def texts(n: int, f: float, s: str, w: int, o: object, p: Pt, m: str | None) -> list[str]:
    return [f"{n!r}{s!r}{s!s}{s!a}", f"{n:>{w}}|{f:.{2}f}|{s:^{w}}", f"{n:05d}{f:e}{n:#x}{n:,}", f"{o}{p.x}{m}", f"{{}}{n}{{", f"{n=}",
            "%d-%s" % (n, s), "%s" % s, "%5.2f|%x" % (f, n), "%r" % (s,), "%(a)s" % {"a": n}, "{}-{}".format(n, s),
            "{0}{1}{0}".format(s, n), "{a:>4}".format(a=n), (b"%d-%s" % (n, b"z")).decode(), (b"%b" % b"q").decode(), str(n) + s * 2,
            s.join(["1", "2"]), ",".join(str(k) for k in range(n)), "".join(c for c in s if c != "a"), str(b"x"), repr(None),
            f"{'nested' if n else ''}{[k for k in range(2)]}", f"{f}" f"{s}" "tail", "a" "b", f"{n:{'>'}{w}}", ascii("é")]


def folds(xs: list[int], ns: list[Num], words: list[str]) -> list[object]:
    return [sum(x for x in xs), sum((x * 2 for x in xs), 1), sum(0.5 for _ in xs), any(x > 2 for x in xs), all(x for x in xs),
            any(n.v for n in ns), all(not n for n in ns), max(x for x in xs), min((x for x in xs if x > 9), default=-1),
            max((n.v for n in ns), key=lambda v: -v), min(words, key=len), max(ns, key=lambda n: n.v).v, sum(len(w) for w in words),
            max((w for w in words), key=len), any([x == 1 for x in xs]), list(x + 1 for x in xs), sorted(x % 3 for x in xs),
            dict((x, str(x)) for x in xs)[1], len(set(x % 2 for x in xs)), tuple(x for x in xs), next(x for x in xs if x > 1),
            "".join(w for w in words), any(w in ("b", "c") for w in words), max(xs, default=0),
            sum(1 for x in xs for y in xs if x < y), min(x for x in [0.5, 1.5]), any(True for _ in ()), max("a", "b"), min((1, 2), (1, 1))]


def containers(xs: list[int], d: dict[str, int]) -> list[object]:
    e = {**d, "z": 9}
    return [list(), dict(), len(set()), tuple(), list("ab"), list((1, 2)), list(range(3)), list(d), sorted(set(xs)), sorted(frozenset(xs)),
            tuple(xs), tuple("ab"), tuple(range(2)), dict([("a", 1)]), dict(d) == d, sorted(e), {**d} == d, [*xs, *xs],
            (*xs, 5), len({*xs, 1}), list(zip(xs, "ab")), list(enumerate("ab")), list(map(inc, xs)), 
            list({1: 2}.items()), [[]] * 2, [0] * 3, (1,) * 2, xs[::-1], xs[1:], "abc"[1], "abc"[::2], (1, 2, 3)[1:], b"ab"[0], xs[-1],
            [x for x in xs if x if x > 1], [(x, y) for x in xs for y in (1, 2)], {x: y for x, y in zip(xs, xs)}[2], bytes([1, 2]), bytes(2),
            bytearray(b"a").hex(), str(range(1, 4)), [a for a, _ in [(1, 2)]], [k for t in [(1, 2), (3, 4)] for k in t]]


def copies(node: Node) -> str:
    deep = copy.deepcopy(node)
    deep.kids[0].v = 99
    deep.tags["a"].add(5)
    deep.pair[1].append(7)
    flat = replace(node, v=8, at=Pt(5, 5.5))
    rows = copy.deepcopy([[1, 2], [3]])
    rows[0].append(4)
    nested = copy.deepcopy({"k": (1, [2])})
    words = copy.deepcopy(("a", 2.5))
    return (f"{node.kids[0].v} {deep.kids[0].v} {sorted(node.tags['a'])} {sorted(deep.tags['a'])} {node.pair} {deep.pair} "
            f"{flat.v} {flat.at.x} {flat.kids is node.kids} {rows} {nested} {words[0]}{words[1]}")


class Fault(Exception):
    code: int

    def __init__(self, code: int, *notes: str) -> None:
        super().__init__(code, *notes)
        self.code = code


@dataclass
class Oops(Exception):
    n: int


class SubFault(Fault):
    pass


def make_fault(n: int) -> Fault:
    return SubFault(n) if n > 1 else Fault(n, "a", "b")


def raising(kind: int) -> str:
    kept = ValueError("kept", 1)
    try:
        if kind == 0:
            raise make_fault(2)
        if kind == 1:
            raise Fault(1, "x")
        if kind == 2:
            raise kept
        if kind == 3:
            raise ValueError
        if kind == 4:
            raise KeyError("k") from kept
        if kind == 5:
            raise (IndexError("i") if kind > 4 else kept)
        if kind == 6:
            raise make_fault(1) from None
        if kind == 7:
            raise ValueError(f"n{kind}", seen(kind))
        if kind == 8:
            raise replace(Oops(2), n=3)
        assert kind < 9, f"kind {kind}"
        assert not kind, seen(kind)
    except Fault as e:
        return f"{type(e).__name__} {e.code} {e.args} {e.__cause__}"
    except (KeyError, IndexError) as e:
        return f"{type(e).__name__} {e} {e.__cause__!r}"
    except AssertionError as e:
        return f"assert {e}"
    except Exception as e:
        return f"{type(e).__name__} {e.args if kind != 8 else 0}"
    return "none"


def ternaries(a: int, n: Num | None, s: str | None, o: object) -> list[object | None]:
    return [a if a > 1 else 2.5, (n or Num(3)).v, s or "none", s and s.upper(), n.v if n else -1, (n and n.v) or 0, a or 1.5, not a or a,
            None if a else 1, (a and "t") or "f", [1] if a else [2], (o if a else 5) == o, "x" if s is None else s, a and a > 0 and a < 9,
            (seen(1) if a else seen(2)) + 1, max(a, 1) if n is not None else 0]


def test_logic() -> None:
    assert [membership(1, "a", None, True, 1.5, Tone.LOW), membership(8, "x", 1, False, 9.5, Tone.HIGH)] == (
        [[True, True, False, True, False, False, True, True, True, True, True, True, True, False, True, True, True,
        True, True, True, True, True, True, True], [False, True, False, False, True, True, True, True, False, False,
        True, True, False, False, False, False, False, False, False, True, False, True, True, False]])
    assert comparisons([1, 2], {1}, {1, 2}, 3, None) == (
        [True, True, True, True, True, True, True, False, False, False, True, True, True, True, True, True, True,
        True, False, False, True, True, True, True, True, True, True, True, True, True, True, True, False, True])
    assert comparisons([1], {1, 2}, {1}, "x", Num(1)) == (
        [True, True, True, True, True, False, False, True, True, False, True, True, False, True, True, True, True,
        True, False, False, True, False, True, True, True, True, True, True, True, False, False, True, False, True])
    assert [truths([], None, Pt(0, 1.0), None, (), None, []), truths([1], Num(1), Pt(1, 1.0), 1, (1,), 0.5, [1])] == (
        [[True, False, True, True, False, True, True, True, False, True, True, True, True, True, True, True, True,
        True, True, False, True, False, False], [False, True, False, False, True, False, False, False, True, False,
        False, True, True, True, True, True, True, True, True, False, True, False, True, True]])
    assert ternaries(0, None, None, 5) + ternaries(3, Num(4), "s", "q") == (
        [2.5, 3, 'none', None, -1, 0, 1.5, True, 1, 'f', [2], True, 'x', 0, 3, 0, 3, 4, 's', 'S', 4, 4, 3, 3, None,
        't', [1], True, 's', True, 2, 3])


def test_values() -> None:
    assert values(Num(2), Pt(1, 2.0)) == [4, 4, 0, 2, 6, 10, 7, 4, [3, 1, 4, 6], 2, 2, 0, [1, 3], 10, 5, 8]
    assert [kinds(o) for o in (1, True, 2.5, "s", [1], {1: 2}, {1}, frozenset([1]), (1, 2), b"b", Num(3), Pt(4, 1.0), Tone.HIGH, None)] == [
        'int',
        'bool+int',
        'float-str',
        'float-str',
        'none',
        'none',
        'none',
        'none',
        'tuple',
        'bytes',
        'num3',
        'pt4',
        'tone2',
        'none',
    ]
    assert known(1, Rank.ONE, Word.A, Pt(1, 1.0), None, [1], (1, 2)) + known(1, Rank.TWO, Word.B, Pt(1, 1.0), Num(1), [], [1]) == (
        [True, False, False, True, True, True, False, False, True, True, False, True, False, False, True, False,
        False, True, True, True, False, True, True, True, False, True, True, False])


def test_numbers_and_text() -> None:
    assert numbers(7, 2.5, True) == (
        [2.5, 2.5, 7, 2.5, 3, 4, 2, 1, 1.0, 0.5, 2, 2.5, 10, 20, 23, 3, 2.5, 49, 4, True, 6.25, 49,
        0.14285714285714285, 128, 1.0, 0.5, -4, 2, -8, 7, -1, 1, True, False, 28, 3, 4, 3, 5, 2, 2, 7.0, 7, 1, True,
        9, 3.0, 3.5, 1, 2, 3, 5])
    assert texts(42, 3.14159, "ab", 6, [1], Pt(1, 1.0), None) == [
        "42'ab'ab'ab'",
        '    42|3.14|  ab  ',
        '000423.141590e+000x2a42',
        '[1]1None',
        '{}42{',
        'n=42',
        '42-ab',
        'ab',
        ' 3.14|2a',
        "'ab'",
        '42',
        '42-ab',
        'ab42ab',
        '  42',
        '42-z',
        'q',
        '42abab',
        '1ab2',
        '0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33,34,35,36,37,38,39,40,41',
        'b',
        "b'x'",
        'None',
        'nested[0, 1]',
        '3.14159abtail',
        'ab',
        '    42',
        "'\\xe9'",
    ]


def test_containers() -> None:
    assert folds([1, 2, 3], [Num(1), Num(2)], ["a", "bcd"]) == (
        [6, 13, 1.5, True, True, True, False, 3, -1, 1, 'a', 2, 4, 'bcd', True, [2, 3, 4], [0, 1, 2], '1', 2, (1, 2,
        3), 2, 'abcd', False, 3, 3, 0.5, False, 'b', (1, 1)])
    assert containers([2, 1], {"q": 1}) == (
        [[], {}, 0, (), ['a', 'b'], [1, 2], [0, 1, 2], ['q'], [1, 2], [1, 2], (2, 1), ('a', 'b'), (0, 1), {'a': 1},
        True, ['q', 'z'], True, [2, 1, 2, 1], (2, 1, 5), 2, [(2, 'a'), (1, 'b')], [(0, 'a'), (1, 'b')], [3, 2], [(1,
        2)], [[], []], [0, 0, 0], (1, 1), [1, 2], [1], 'b', 'ac', (2, 3), 97, 1, [2], [(2, 1), (2, 2), (1, 1), (1,
        2)], 2, b'\x01\x02', b'\x00\x00', '61', 'range(1, 4)', [1], [1, 2, 3, 4]])
    assert copies(Node(1, [Node(2, [], Pt(0, 0.0), {}, (0, []))], Pt(1, 1.5), {"a": {1}}, (3, [4]))) == (
        "2 99 [1] [1, 5] (3, [4]) (3, [4, 7]) 8 5 True [[1, 2, 4], [3]] {'k': (1, [2])} a2.5")
    assert [raising(k) for k in range(11)] == [
        'SubFault 2 (2,) None',
        "Fault 1 (1, 'x') None",
        "ValueError ('kept', 1)",
        'ValueError ()',
        "KeyError 'k' ValueError('kept', 1)",
        'IndexError i None',
        "Fault 1 (1, 'a', 'b') None",
        "ValueError ('n7', 7)",
        'Oops 0',
        'assert kind 9',
        'assert kind 10',
    ]


def bound_among_items(xs: list[int]) -> str:
    kept = [sum((y := x + 1) for x in xs if x), len(xs)]
    twice = [max((y := x * 2) for x in xs), kept[0], min((y := x * 3) for x in xs)]
    joined: Callable[[], list[int]] = lambda: [(z := x + 1) for x in xs] + [(z := x + 2) for x in xs]
    return f"{kept[0]} {kept[1]} {twice[0]} {twice[1]} {twice[2]} {joined()}"


def test_walrus_among_items() -> None:
    assert bound_among_items([3, 1, 2]) == "9 3 6 9 3 [4, 2, 3, 5, 3, 4]"


def after(xs: list[int], ws: list[str]) -> str:
    y = -1
    last: str | None = None
    ks = [[(y := x * 2) + k for k in range(2)] for x in xs]
    n = sum((z := x + 1) for x in xs if x)
    seen = {(w := q.upper()): len(w) for q in ws}
    big = {(m := x) for x in xs if (h := x + 1) > 2}
    if any((last := q) == "b" for q in ws):
        y += 1
    f: Callable[[int], list[int]] = lambda c: [(t := c + x) for x in xs]
    if all((p := x) > 0 for x in xs):
        y += 100
    while any((r := x) > y for x in xs):
        y += 1
    return f"{ks} {n} {y} {last} {sorted(seen.items())} {sorted(big)} {f(1)}"


def test_walrus_of_a_comprehension() -> None:
    assert after([1, 2, 3], ["a", "b", "c"]) == (
        "[[2, 3], [4, 5], [6, 7]] 9 107 b [('A', 1), ('B', 1), ('C', 1)] [2, 3] [2, 3, 4]")
    assert after([], []) == "[] 0 99 None [] [] []"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_logic, test_logic.__name__)
    registry.add_test_method(test_values, test_values.__name__)
    registry.add_test_method(test_numbers_and_text, test_numbers_and_text.__name__)
    registry.add_test_method(test_containers, test_containers.__name__)
    registry.add_test_method(test_walrus_among_items, test_walrus_among_items.__name__)
    registry.add_test_method(test_walrus_of_a_comprehension, test_walrus_of_a_comprehension.__name__)

# natpy-test: kind=case expect=run
# summary: statements in every form their C++ takes: targets in lists, nested and starred, that are locals, fields, items
#   and module variables; several values assigned at once; slices copied between sequences; `range` with every kind of
#   step and bound; enumerate, zip and reversed; `del` of locals, items, slices and properties; augmented assignment to
#   items keyed by tuples and calls; walruses in tests; handlers that name exceptions of modules; values nobody reads
# exercises: 03-semantics/control-flow.md, 03-semantics/operators-dunders.md, 02-runtime-library/collections.md,
#   02-runtime-library/exceptions.md
from __future__ import annotations

import json
from array import array
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from enum import Enum

from natpy import value_type
from test_registry import ITestRegistry

log: list[str] = []
counter: int = 0
module_a: int = 1


def seen(n: int) -> int:
    log.append(str(n))
    return n


def drain() -> str:
    out = " ".join(log)
    log.clear()
    return out


@value_type
@dataclass
class Pt:
    x: int
    y: int


class Tone(Enum):
    LOW = 1
    HIGH = 2


class Cell:
    v: int
    name: str
    other: Cell | None

    def __init__(self, v: int) -> None:
        self.v = v
        self.name = "n"
        self.other = None

    @property
    def twice(self) -> int:
        return self.v * 2

    @twice.setter
    def twice(self, n: int) -> None:
        self.v = n // 2

    @twice.deleter
    def twice(self) -> None:
        log.append("deleted")
        self.v = 0

    def __iadd__(self, n: int) -> Cell:
        log.append("iadd")
        self.v += n
        return self


class Table:
    cells: dict[tuple[int, int], int]

    def __init__(self) -> None:
        self.cells = {}

    def __getitem__(self, key: tuple[int, int]) -> int:
        return self.cells.get(key, 0)

    def __setitem__(self, key: tuple[int, int], v: int) -> None:
        self.cells[key] = v

    def __delitem__(self, key: tuple[int, int]) -> None:
        log.append(f"del{key[0]}{key[1]}")
        del self.cells[key]


def pair() -> tuple[int, str]:
    return (4, "q")


def targets(xs: list[int], c: Cell, d: dict[str, int]) -> str:
    global counter
    [a, b] = xs[:2]
    [p, [q, r]] = (1, (2, "s"))
    first, *rest = xs
    *front, last = xs
    c.v, d["k"], counter = 7, 8, 9
    (c.name, xs[0]) = ("m", 20)
    m, (n, *o) = 1, [2, 3, 4]
    c.twice, _ = 10, 0
    u = v = w = seen(3)
    c.v = d["z"] = u + 1
    e, f = pair()
    f2, e = f, e = "x", 5
    return f"{a}{b} {p}{q}{r} {first}{rest} {front}{last} {c.v}{c.name} {sorted(d.items())} {counter} {m}{n}{o} {u}{v}{w} {e}{f}"


def chained(c: Cell) -> str:
    a, b = p = (1, "x")
    m, (n, *o) = q = 1, [2, 3]
    f: float = 0.5
    g: int | None = None
    f, g = r = (2.5, 3)
    c.v, c.name = s = (6, "s")
    t, u = v, w = pair()
    (h, i) = k = [1, 2]
    y, z = x, last = None, 5
    return f"{a}{b}{p} {m}{n}{o}{q} {f}{g}{r} {c.v}{c.name}{s} {t}{u}{v}{w} {h}{i}{k} {x}{last}{y}{z}"


def at_once(maybe: int | None, c: Cell) -> str:
    global module_a
    a, b = 1, 2.5
    s, t = "s", [1]
    g, h = (lambda x: x + 1), len(t)
    n, k = maybe, None
    i, j = Tone.LOW, Pt(1, 2)
    module_a, z = 5, 6
    x, y = c, c.other
    a, b2 = b2_of(a), a
    ok, no = True, not a
    return f"{a}{b}{b2} {s}{t} {h} {n}{k} {i.value}{j.x} {module_a}{z} {x.v}{y is None} {ok}{no}"


def b2_of(a: int) -> int:
    return a + 40


def slices() -> str:
    a = [0] * 6
    b = [1, 2, 3, 4, 5, 6]
    a[0:3] = b[2:5]
    a[3:] = b[:2]
    f = [0.5, 1.5]
    g = [2.5, 3.5, 4.5]
    f[0:1] = g[1:]
    s = ["a", "b"]
    t = ["c", "d", "e"]
    s[1:] = t[0:2]
    ps = [Pt(1, 1), Pt(2, 2)]
    qs = [Pt(3, 3)]
    ps[:1] = qs[:]
    flags = [True, False, True]
    flags[0:2] = flags[1:]
    m = bytearray(b"abcdef")
    m[0:2] = b"XYZ"[1:]
    m[2:4] = m[4:6]
    arr = array("i", [1, 2, 3, 4])
    arr[0:2] = arr[2:4]
    a[::2] = b[1::2]
    a[1:1] = (8, 9)
    tones = [Tone.LOW, Tone.HIGH]
    tones[0:1] = tones[1:2]
    return f"{a} {f} {s} {[p.x for p in ps]} {flags} {bytes(m)!r} {arr.tolist()} {[t.value for t in tones]}"


def extends(xs: list[int], ys: list[int]) -> str:
    n = 1
    xs.extend([1, n + 1])
    xs.extend([seen(5), seen(6)])
    xs.extend([*ys, 3])
    xs.extend([(n := 4), n])
    xs.extend(ys[1:])
    xs.extend([])
    fs = [0.5]
    fs.extend([1.5, 2.0])
    bs = [True]
    bs.extend([False, n > 3])
    ss = ["a"]
    ss.extend(["b", "c"])
    arr = array("d")
    arr.extend([1.5, 2.5])
    return f"{xs} {fs} {bs} {ss} {arr.tolist()} {n}"


def ranges(k: int, xs: list[int], t: tuple[int, int, int], neg: int) -> list[str]:
    drain()  # what another test left
    out: list[str] = []
    out.append(str([i for i in range(0, 10, +3)]) + str([i for i in range(9, 0, -4)]) + str([i for i in range(3, 0, ~0)]))
    s = ""
    for i in range(0, 6, k):
        s += str(i)
    for i in range(6, 0, neg):
        s += str(i)
    for i in range(k, len(xs)):
        s += str(xs[i])
    for i in range(len(t)):
        s += str(t[i])
    for i in range(k):
        i += 5
        s += str(i)
    end = len(xs)
    for i in range(end):
        end -= 1
        s += str(i)
    for i in range(seen(1), seen(5), seen(2)):
        s += str(i)
    r = range(2, 8, 2)
    for i in r:
        s += str(i)
    for i in reversed(range(3)):
        s += str(i)
    out.append(s + drain())
    return out


def walks(xs: list[int], ys: list[str], pairs: list[tuple[int, str]], base: int) -> str:
    s = ""
    for i, x in enumerate(xs):
        s += f"{i}{x}"
    for i, x in enumerate(xs, 0):
        s += f"{i}{x}"
    for i, x in enumerate(xs, base):
        s += f"{i}{x}"
    for i, x in enumerate(xs, start=2):
        s += f"{i}{x}"
    for _, x in enumerate(xs):
        s += f"{x}"
    for i, _ in enumerate(xs):
        s += f"{i}"
    for i, (a, b) in enumerate(pairs):
        s += f"{i}{a}{b}"
    for x, y in zip(xs, ys):
        s += f"{x}{y}"
    for x, y in zip(xs, ("t", "u")):
        s += f"{x}{y}"
    for [a, b] in pairs:
        s += f"{a}{b}"
    for a, b in pairs:
        a += 1
        s += f"{a}{b}"
    for x in reversed(xs):
        s += f"{x}"
    for a, b in reversed(pairs):
        s += f"{a}{b}"
    for x in reversed((1, 2)):
        s += f"{x}"
    for c in "ab":
        s += c
    for v in b"ab":
        s += str(v)
    for tone in Tone:
        s += str(tone.value)
    for k, *more in [(1, 2, 3)]:
        s += f"{k}{more}"
    d = {1: "a"}
    for k, y in d.items():
        s += f"{k}{y}"
    for item in d.items():
        s += f"{item}"
    for k in list(d):
        d[k + 1] = "b"
        if k > 2:
            break
    else:
        s += "else"
    return s + str(len(d))


def deletes(xs: list[int], c: Cell, given: list[int]) -> str:
    local = [1, 2]
    text = "gone"
    n = 5
    del local, n
    del text
    del given
    del xs[0]
    del xs[-1], xs[1:2]
    d = {"a": 1, "b": 2}
    del d["a"]
    t = Table()
    t[1, 2] = 3
    t[1, 3] = 4
    del t[1, 2]
    del t[seen(1), seen(3)]
    del c.twice
    m = bytearray(b"abc")
    del m[0]
    del m[1:]
    return f"{xs} {d} {len(t.cells)} {c.v} {bytes(m)!r} {drain()}"


def augmented(xs: list[int], c: Cell) -> str:
    t = Table()
    t[1, 2] += 5
    t[seen(1), seen(2)] += seen(3)
    d = {(0, 1): 2, (1, 1): 4}
    d[0, 1] += 3
    d[seen(1), 1] *= 2
    xs[seen(0)] += seen(7)
    xs[0:2] += [9]
    c.v += seen(1)
    c.twice += 2
    c += 3
    cells = [c]
    cells[0] += 4
    cells[seen(0)].v -= 1
    n = 3
    n += (n := 5)
    n <<= 2
    f = 1.5
    f //= 1
    f **= 2
    s = "a"
    s += "b" + s
    b = True
    b &= n > 100
    b |= False
    k = 7
    k %= 4
    k ^= 1
    return f"{t[1, 2]} {sorted(d.items())} {xs} {c.v} {n} {f} {s} {b} {k} {drain()}"


def tests(xs: list[int], c: Cell | None) -> str:
    s = ""
    if (n := len(xs)) > 5:
        s += "many"
    elif (m := n * 2) > 3:
        s += f"some{m}"
    elif not xs:
        s += "none"
    else:
        s += "few"
    i = 0
    while (x := seen(i)) < 3:
        i += 1
        s += str(x)
    assert (total := sum(xs)) >= 0, "negative"
    s += str(total)
    if c is not None and (v := c.v) > 1:
        s += str(v)
    if c and c.other is None:
        s += "alone"
    if not (c and c.other):
        s += "!"
    if xs and not c:
        s += "?"
    return s + drain()


def handlers(kind: int) -> str:
    out = ""
    try:
        if kind == 0:
            json.loads("{")
        elif kind == 1:
            raise KeyError("k")
        elif kind == 2:
            raise OSError(2, "no file")
        elif kind == 3:
            raise ValueError
    except json.JSONDecodeError as e:
        out += "json" + str(e.pos)
    except (KeyError, OSError) as e:
        out += type(e).__name__
    except ValueError:
        out += "value"
    else:
        out += "else"
    finally:
        out += "."
    try:
        out += "x"
    except (json.JSONDecodeError, IndexError):
        out += "never"
    return out


def leaves(xs: list[int]) -> str:
    out = ""
    for x in xs:
        try:
            if x == 1:
                continue
            if x == 3:
                break
            out += str(x)
        finally:
            out += "f"
    while True:
        try:
            out += "w"
            break
        finally:
            out += "f"
    return out + str(early(1)) + str(early(5))


def early(n: int) -> int | None:
    try:
        if n > 3:
            return n * 2
        return None
    finally:
        log.append("early")


def nothing(n: int) -> None:
    try:
        if n > 1:
            return
        log.append("low")
    finally:
        log.append("done")


def unread(xs: list[int], flag: bool) -> str:
    1
    "text"
    ...
    xs
    flag or log.append("or")
    flag and log.append("and")
    log.append("then") if flag else log.append("other")
    (seen(1), seen(2))
    [seen(3)]
    seen(4) + 1
    not flag
    flag and seen(5) and seen(6)
    -seen(7)
    xs[0]
    seen(8) < seen(9) < seen(1)
    nothing(1) if flag else None
    lambda: seen(0)
    nothing(2)
    return drain()


def flags_of(n: int) -> int:
    fs = [True, False, True]
    ns = [1.5, 2.5]
    count = 0
    for i in range(3):
        if fs[i]:
            count += n
    for i in range(2):
        count += int(ns[i])
    return count


def test_targets() -> None:
    assert targets([1, 2, 3], Cell(1), {}) == "12 12s 1[2, 3] [1, 2]3 4m [('k', 8), ('z', 4)] 9 12[3, 4] 333 5x"
    assert chained(Cell(1)) == "1x(1, 'x') 12[3](1, [2, 3]) 2.53(2.5, 3) 6s(6, 's') 4q4q 12[1, 2] None5None5"
    assert at_once(None, Cell(3)) + at_once(2, Cell(3)) == (
        '412.51 s[1] 1 NoneNone 11 56 3True TrueFalse412.51 s[1] 1 2None 11 56 3True TrueFalse')
    assert slices() == (
        "[2, 8, 9, 4, 4, 1, 6] [3.5, 4.5, 1.5] ['a', 'c', 'd'] [3, 2] [False, True, True] b'YZefef' [3, 4, 3,"
        ' 4] [2, 2]'
    )
    assert extends([], [7, 8]) == (
        "[1, 2, 5, 6, 7, 8, 3, 4, 4, 8] [0.5, 1.5, 2.0] [True, False, True] ['a', 'b', 'c'] [1.5, 2.5] 4")
    assert drain() == "3 5 6"


def test_loops() -> None:
    assert ranges(2, [5, 6, 7], (1, 2, 3), -2) == (
        ['[0, 3, 6, 9][9, 5, 1][3, 2, 1]', '024642712356012132462101 5 2'])
    assert walks([5, 6], ["a", "b"], [(1, "p"), (2, "q")], 3) == (
        "0516051635462536560101p12q5a6b5t6u1p2q2p3q652q1p21ab9798121[2, 3]1a(1, 'a')else2")
    assert leaves([0, 1, 2, 3, 4]) + drain() == '0ff2ffwfNone10early early'


def test_items() -> None:
    assert deletes([1, 2, 3, 4, 5], Cell(4), [1]) == "[2, 4] {'b': 2} 0 0 b'b' del12 1 3 del13 deleted"
    assert augmented([1, 2, 3], Cell(2)) == (
        '8 [((0, 1), 5), ((1, 1), 8)] [8, 2, 9, 3] 10 32 1.0 aba False 2 1 2 3 1 0 7 1 iadd iadd 0')


def test_control() -> None:
    assert [tests([], None), tests([1], Cell(2)), tests([1, 2], None), tests([1, 2, 3, 4, 5, 6], Cell(1))] == (
        ['none0120!0 1 2 3', 'few01212alone!0 1 2 3', 'some40123!?0 1 2 3', 'many01221alone!0 1 2 3'])
    assert [handlers(k) for k in range(5)] == ['json1.x', 'KeyError.x', 'FileNotFoundError.x', 'value.x', 'else.x']
    assert unread([1], True) + "|" + unread([1], False) == (
        'and then 1 2 3 4 5 6 7 8 9 1 low done done|or other 1 2 3 4 7 8 9 1 done')
    assert flags_of(3) == 9


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_targets, test_targets.__name__)
    registry.add_test_method(test_loops, test_loops.__name__)
    registry.add_test_method(test_items, test_items.__name__)
    registry.add_test_method(test_control, test_control.__name__)

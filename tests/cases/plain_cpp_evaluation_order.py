# natpy-test: kind=case expect=run
# summary: expressions, range and list loops, f-strings and comprehensions emitted as plain C++, with no
#   evaluation-order lambda, keep Python's order, errors and lifetimes.
# exercises: 03-semantics/control-flow.md, 04-compiler-internals/conversion-ir.md

from __future__ import annotations

import math
from dataclasses import dataclass

from natpy import value_type
from test_registry import ITestRegistry

log: list[str] = []


def note(tag: str, value: int) -> int:
    log.append(tag)
    return value


def drain() -> str:
    text = ",".join(log)
    log.clear()
    return text


class Holder:
    name: str
    items: list[int]

    def __init__(self, name: str, items: list[int]) -> None:
        self.name = name
        self.items = items

    def renamed(self, name: str) -> str:
        self.name = name
        return name

    def grow(self) -> int:
        self.items.append(9)
        return len(self.items)

    def __add__(self, other: Holder) -> Holder:
        log.append("add")
        return Holder(self.name + other.name, self.items + other.items)

    def scaled(self, k: float, n: int) -> str:
        return f"{self.name}:{k}:{n}"


def error_of(kind: int, xs: list[int], zero: int) -> str:
    try:
        if kind == 0:
            t = (xs[10], 1 // zero)
            return str(t)
        if kind == 1:
            t = (1 // zero, xs[10])
            return str(t)
        if kind == 2:
            return str(xs[10] + 1 // zero)
        if kind == 3:
            return str(1 // zero + xs[10])
        if kind == 4:
            return str(math.sqrt(-1.0 - zero) + 1 / zero)
        if kind == 5:
            return str(1 / zero + math.sqrt(-1.0 - zero))
        if kind == 6:
            return str(max(xs[10], 1 % zero))
        if kind == 7:
            return str(xs[10] < xs[11])
        if kind == 8:
            return str(10.0 ** 2 * 1e200 ** 2 + 1 / zero)
    except IndexError as e:
        return f"index {e}"
    except ZeroDivisionError:
        return "zero"
    except OverflowError:
        return "overflow"
    except ValueError:
        return "domain"
    return "none"


def test_errors() -> None:
    xs = [1, 2, 3]
    got = [error_of(k, xs, 0) for k in range(9)]
    assert got == ["index list index out of range", "zero", "index list index out of range", "zero", "domain", "zero",
                   "index list index out of range", "index list index out of range", "overflow"], str(got)


def test_arithmetic() -> None:
    n = 5
    assert (n := 7) + n == 14
    assert n - (n := 2) == 5
    assert n * (n := 3) + n == 9
    assert -n == -3 and -(n + 1) == -4 and -1 - -1 == 0
    big = 2**62
    assert big - 1 + big == 9223372036854775807
    assert (n % 2, n // 2, n / 2, n**2, float(n) ** 2, 7.5 % n, 7.5 // n) == (1, 1, 1.5, 9, 9.0, 1.5, 2.0)
    assert max(1, n, 2) == 3 and min(4, n, 5) == 3 and max(1.5, n) == 3 and min(n, 0.5) == 0.5
    assert max(note("a", 1), note("b", 2)) == 2 and drain() == "a,b"


def test_chains() -> None:
    n = 4
    hits = [i for i in range(-2, 8) if 0 <= i < n]
    assert hits == [0, 1, 2, 3]
    assert 0 < note("mid", 2) < note("end", 3) and drain() == "mid,end"
    assert not (5 < note("mid", 2) < note("end", 3)) and drain() == "mid"
    assert 1 < n <= 4 < 5 != n


def test_membership() -> None:
    text = "+"
    assert text in ("+", "-") and text not in ("*", "/")
    assert (note("n", 3) in (1, 2, 3)) and drain() == "n"
    assert (note("n", 3) not in [1, 2]) and drain() == "n"
    assert "ab"[1:] in ["b", "c"]
    h = Holder("x", [1])
    assert h.grow() in h.items + [2]
    assert note("needle", 1) in [note("hay", 1)] and drain() == "needle,hay"
    assert "a\0b" in ("a", "a\0b") and "a" not in ("a\0b", "")


def test_reads_against_effects() -> None:
    h = Holder("old", [1, 2])
    assert (h.name, h.renamed("new"), h.name) == ("old", "new", "new")
    assert f"{h.name}-{h.renamed('newer' + str(len(h.items)))}-{h.name}" == "new-newer2-newer2"
    assert (len(h.items), h.grow(), len(h.items)) == (2, 3, 3)
    assert len(h.items) + h.grow() + len(h.items) == 3 + 4 + 4
    word = "one" + str(len(h.items))
    assert f"{word}{(word := 'two' + word)}{word}" == "one4twoone4twoone4"
    assert f"{len(h.items):03d}|{word!r}|{1.5:.3f}|{'a'}\0{word}" == "004|'twoone4'|1.500|a\0twoone4"
    assert f"{h.name.upper()}{h.renamed('z')}{h.name}" == "NEWER2zz"


def test_receivers() -> None:
    a = Holder("a", [1])
    b = Holder("b", [2])
    assert (a + b).scaled(1.0 / len(a.items), note("arg", 3)) == "ab:1.0:3" and drain() == "add,arg"
    a_or_b = a
    assert a_or_b.scaled(2.0, len((a_or_b := b).name)) == "a:2.0:1" and a_or_b is b


def test_loops() -> None:
    seen: list[int] = []
    for i in range(3):
        seen.append(i)
        i = 10
        seen.append(i)
    assert seen == [0, 10, 1, 10, 2, 10]
    n = 3
    total = 0
    for j in range(n):
        n = 100
        total += j
    assert total == 3 and n == 100
    assert [k for k in range(10, 0, -4)] == [10, 6, 2]
    step = 3
    assert [k for k in range(0, 7, step)] == [0, 3, 6]
    x = 4
    assert [x for x in range(x)] == [0, 1, 2, 3] and x == 4
    try:
        for q in range(note("start", 1), note("stop", 3)):
            seen.append(q)
    finally:
        assert drain() == "start,stop"
    live = [1, 2, 3]
    for v in live:
        if v < 3:
            live.append(v + 10)
    assert live == [1, 2, 3, 11, 12]
    for v in live:
        live = [v]
    assert live == [12]
    for pair in [(1, 2), (3, 4)]:
        first, other = pair
        seen.append(first + other)
    assert seen[-2:] == [3, 7]


def squares(n: int) -> list[int]:
    return [i * i for i in range(n)]


def words(texts: list[str]) -> dict[str, int]:
    if not texts:
        return {t: 0 for t in texts}
    return {t: len(t) for t in texts if t}


def as_iterable(items: list[int]) -> list[int] | None:
    if len(items) > 100:
        return None
    return [i + 1 for i in items]


def test_comprehensions() -> None:
    __result = 5
    items = [items for items in range(3)]
    grid = [[r * c for c in range(3)] for r in range(3)]
    text = ["__result" + str(__result) for _ in range(1)]
    kept: list[int] = [v for v in items if v != 1]
    letters = {c for c in "aab"}
    assert items == [0, 1, 2] and grid[2] == [0, 2, 4] and text == ["__result5"] and kept == [0, 2]
    assert len(letters) == 2 and squares(4) == [0, 1, 4, 9] and words(["a", "", "bcd"]) == {"a": 1, "bcd": 3}
    assert words([]) == {} and as_iterable([1]) == [2]
    kept = [v + len(kept) for v in kept]
    assert kept == [2, 4]
    try:
        bad = [1 // v for v in items]
        assert False, str(bad)
    except ZeroDivisionError:
        pass


def test_sort_keys() -> None:
    counts = {"b": 2, "a": 2, "c": 5}
    assert sorted(counts, key=lambda k: (-counts[k], k)) == ["c", "a", "b"]
    assert max([3, 1, 2], key=lambda v: -v) == 1


def pick(name: str, count: int, share: float) -> str:
    label = name or "none"
    size = count or len(name) + 7
    both = count and size
    kept = name and "some"
    part = share or 0.5
    return f"{label}|{size}|{both}|{kept}|{part}"


def test_fixed_tuple_members() -> None:
    pairs = [("b", 2), ("a", 2), ("c", 9)]
    assert sorted(pairs, key=lambda kv: (-kv[1], kv[0])) == [("c", 9), ("a", 2), ("b", 2)]
    pair = ("x", 1)
    swapped = (pair[-1], pair[0], (pair := ("y", 5))[1], pair[0])
    assert swapped == (1, "x", 5, "y")


def test_value_of_or_and() -> None:
    assert pick("", 0, 0.0) == "none|7|0||0.5"
    assert pick("ab", 3, 1.5) == "ab|3|3|some|1.5"
    assert pick("", 5, 0.25) == "none|5|5||0.25"


REBOUND: int = 1
TRACE: list[str] = []
SMALLEST: int = -9223372036854775808


def rebind_module() -> int:
    global REBOUND
    REBOUND += 10
    return REBOUND


@value_type
@dataclass
class Ranked:
    a: int

    def __lt__(self, other: Ranked) -> bool:
        TRACE.append(f"lt {self.a} {other.a}")
        return self.a < other.a


def ranked(n: int) -> Ranked:
    TRACE.append(f"make {n}")
    if n > 9:
        raise ValueError("too big")
    return Ranked(n)


def test_names_rebound_by_a_sibling() -> None:
    i = 3
    pair = (i, (i := 9))
    assert pair == (3, 9)
    p, q = i, (i := 2)
    assert (p, q) == (9, 2)
    assert (REBOUND, rebind_module(), REBOUND) == (1, 11, 11)
    i = 5
    assert 9 > i > (i := 2) > 1
    assert 0 < REBOUND < rebind_module()
    chosen = i if (i := 0) else i + 1
    assert (chosen, i) == (1, 0)
    assert [n if (n := x) else -1 for x in range(3)] == [-1, 1, 2]


def test_largest_and_smallest() -> None:
    a, b = Ranked(1), Ranked(2)
    assert max(a, b, ranked(3)).a == 3
    assert TRACE == ["make 3", "lt 1 2", "lt 2 3"]
    TRACE.clear()
    try:
        min(a, b, ranked(30))
        assert False
    except ValueError:
        assert TRACE == ["make 30"]
    flags = [max(True, False), min(True, False)]
    assert f"{max(True, False)} {flags} {-True}" == "True [True, False] -1"
    x: int = -9223372036854775808
    f: float = -9223372036854775808
    assert x == SMALLEST and str(x) == "-9223372036854775808" and f == -2.0 ** 63


def test_missing_text_in_an_fstring() -> None:
    names: list[str | None] = [None, "n"]
    assert [f"<{name}>" for name in names] == ["<None>", "<n>"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_errors, test_errors.__name__)
    registry.add_test_method(test_arithmetic, test_arithmetic.__name__)
    registry.add_test_method(test_chains, test_chains.__name__)
    registry.add_test_method(test_membership, test_membership.__name__)
    registry.add_test_method(test_reads_against_effects, test_reads_against_effects.__name__)
    registry.add_test_method(test_receivers, test_receivers.__name__)
    registry.add_test_method(test_loops, test_loops.__name__)
    registry.add_test_method(test_comprehensions, test_comprehensions.__name__)
    registry.add_test_method(test_sort_keys, test_sort_keys.__name__)
    registry.add_test_method(test_value_of_or_and, test_value_of_or_and.__name__)
    registry.add_test_method(test_fixed_tuple_members, test_fixed_tuple_members.__name__)
    registry.add_test_method(test_names_rebound_by_a_sibling, test_names_rebound_by_a_sibling.__name__)
    registry.add_test_method(test_largest_and_smallest, test_largest_and_smallest.__name__)
    registry.add_test_method(test_missing_text_in_an_fstring, test_missing_text_in_an_fstring.__name__)

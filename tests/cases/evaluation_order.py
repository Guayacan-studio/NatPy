# natpy-test: kind=case expect=run
# summary: operands evaluate left to right, exactly once, as in CPython: call arguments (positional, then keyword as written, on every C++ compiler), receivers before arguments, operator operands, subscripts and slices, walrus rebinds, builtins, stores
# exercises: 03-semantics/control-flow.md §5, 03-semantics/functions-and-calls.md

from __future__ import annotations
from test_registry import ITestRegistry

LOG: list[str] = []
COUNTER: int = 0


def t(tag: str, v: int) -> int:
    LOG.append(tag)
    return v


def ts(tag: str, v: str) -> str:
    LOG.append(tag)
    return v


def take() -> list[str]:
    out = list(LOG)
    LOG.clear()
    return out


def f2(a: int, b: int) -> str:
    return str(a) + "," + str(b)


def f3(a: int, b: int, c: int) -> str:
    return str(a) + "," + str(b) + "," + str(c)


def kw(a: int, b: int = 0, c: int = 0) -> str:
    return str(a) + "," + str(b) + "," + str(c)


def joined(*parts: int) -> str:
    return ",".join([str(p) for p in parts])


def bump_global() -> int:
    global COUNTER
    COUNTER += 1
    return COUNTER


class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def m(self, a: int, b: int) -> str:
        return str(self.v) + ":" + str(a) + "," + str(b)

    def __add__(self, other: Box) -> Box:
        LOG.append("add")
        return Box(self.v + other.v)

    def __getitem__(self, i: int) -> int:
        LOG.append("getitem")
        return self.v + i


class Counter:
    n: int

    def __init__(self) -> None:
        self.n = 0

    def bump(self) -> int:
        self.n += 1
        return self.n


def mk(tag: str, v: int) -> Box:
    LOG.append(tag)
    return Box(v)


def test_call_arguments() -> None:
    LOG.clear()
    assert f2(t("a", 1), t("b", 2)) == "1,2"
    assert take() == ["a", "b"]
    assert f3(t("a", 1), t("b", 2), t("c", 3)) == "1,2,3"
    assert take() == ["a", "b", "c"]
    assert kw(t("a", 1), c=t("c", 3), b=t("b", 2)) == "1,2,3"
    assert take() == ["a", "c", "b"]
    assert joined(t("a", 1), t("b", 2), t("c", 3)) == "1,2,3"
    assert take() == ["a", "b", "c"]
    assert mk("recv", 3).m(t("a", 1), t("b", 2)) == "3:1,2"
    assert take() == ["recv", "a", "b"]
    assert Box(t("a", 1)).m(t("b", 2), t("c", 3)) == "1:2,3"
    assert take() == ["a", "b", "c"]
    # A builtin's arguments too, each evaluated exactly once.
    assert max(t("a", 1), t("b", 2)) == 2
    assert take() == ["a", "b"]
    assert min(t("a", 5), t("b", 2), t("c", 9)) == 2
    assert take() == ["a", "b", "c"]
    assert divmod(t("a", 7), t("b", 2)) == (3, 1)
    assert take() == ["a", "b"]
    assert pow(t("a", 2), t("b", 3)) == 8
    assert take() == ["a", "b"]
    assert isinstance(mk("o", 1), Box)
    assert take() == ["o"]
    assert sorted([t("a", 3), t("b", 1)]) == [1, 3]
    assert take() == ["a", "b"]
    assert str(t("a", 1)) + str(t("b", 2)) == "12"
    assert take() == ["a", "b"]


def test_reads_against_effects() -> None:
    c = Counter()
    assert f2(c.n, c.bump()) == "0,1"
    assert f2(c.bump(), c.n) == "2,2"
    c = Counter()
    assert c.n + c.bump() == 1
    global COUNTER
    COUNTER = 10
    assert f2(COUNTER, bump_global()) == "10,11"
    x = 1
    y = 5
    assert x + (x := y) == 6
    x = 1
    assert f2(x, x := y) == "1,5"
    x = 1
    assert f3(x, (x := x + 1), x) == "1,2,2"
    b = Box(1)
    assert b.m(b.v, (b := Box(7)).v) == "1:1,7"


def test_operators_and_subscripts() -> None:
    LOG.clear()
    assert t("l", 1) + t("r", 2) == 3
    assert take() == ["l", "r"]
    assert t("l", 1) * t("r", 2) - t("z", 3) == -1
    assert take() == ["l", "r", "z"]
    assert t("a", 7) // t("b", 2) == 3
    assert take() == ["a", "b"]
    assert t("a", 2) ** t("b", 3) == 8
    assert take() == ["a", "b"]
    assert ts("a", "x") + ts("b", "y") == "xy"
    assert take() == ["a", "b"]
    assert (mk("l", 1) + mk("r", 2)).v == 3
    assert take() == ["l", "r", "add"]
    assert mk("recv", 3)[t("i", 1)] == 4
    assert take() == ["recv", "i", "getitem"]
    xs = [10, 20, 30]
    assert xs[t("i", 1)] + xs[t("j", 2)] == 50
    assert take() == ["i", "j"]
    s = "abcdef"
    assert s[t("lo", 1):t("hi", 3)] == "bc"
    assert take() == ["lo", "hi"]
    assert (t("a", 1) < t("b", 2)) == True
    assert take() == ["a", "b"]
    assert t("a", 1) < t("b", 2) < t("c", 3)
    assert take() == ["a", "b", "c"]
    assert not (t("a", 3) < t("b", 2) < t("c", 3))
    assert take() == ["a", "b"]
    assert t("a", 1) in [t("b", 1), t("c", 2)]
    assert take() == ["a", "b", "c"]
    assert -t("a", 1) + abs(t("b", -2)) == 1
    assert take() == ["a", "b"]
    assert [t("x", i) + t("y", i) for i in range(2)] == [0, 2]
    assert take() == ["x", "y", "x", "y"]
    assert f"{t('a', 1)}-{t('b', 2)}" == "1-2"
    assert take() == ["a", "b"]
    assert {t("k1", 1): t("v1", 2), t("k2", 3): t("v2", 4)} == {1: 2, 3: 4}
    assert take() == ["k1", "v1", "k2", "v2"]


def test_stores() -> None:
    LOG.clear()
    d: dict[str, int] = {}
    d[ts("k", "k")] = t("v", 1)
    assert d == {"k": 1}
    assert take() == ["v", "k"]
    xs = [10, 20, 30]
    xs[t("i", 0)] += t("v", 1)
    assert xs == [11, 20, 30]
    assert take() == ["i", "v"]
    b = Box(0)
    b.v = t("v", 5)
    assert b.v == 5
    assert take() == ["v"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_call_arguments, test_call_arguments.__name__)
    registry.add_test_method(test_reads_against_effects, test_reads_against_effects.__name__)
    registry.add_test_method(test_operators_and_subscripts, test_operators_and_subscripts.__name__)
    registry.add_test_method(test_stores, test_stores.__name__)

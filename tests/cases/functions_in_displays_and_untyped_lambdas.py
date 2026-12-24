# natpy-test: kind=case expect=run
# summary: functions stored through displays whose slots are wider than their signatures, at module and class level, and
#   lambdas bound to a name without an annotation, whose bodies are typed by their calls
# exercises: 03-semantics/control-flow.md, 03-semantics/functions-and-calls.md
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from test_registry import ITestRegistry

type Filter = Callable[[list[str]], object | None]
type Num = Callable[[int], float]


def f_pad(args: list[str]) -> str:
    return f"{len(args)}"


def f_len(args: list[str]) -> int:
    return len(args)


def f_none(args: list[str]) -> None:
    return None


def dbl(x: int) -> int:
    return 2 * x


# These functions are named nowhere else, so their parameters stay borrowed.
FILTERS: dict[str, Filter] = {"pad": f_pad, "len": f_len, "none": f_none, "first": lambda a: a[0]}
FIRST: tuple[Filter, Num] = (f_pad, dbl)
SEVERAL: tuple[Filter, ...] = (f_pad, f_len)
MAYBE: Filter | None = f_pad
NESTED: dict[str, list[Filter]] = {"a": [f_pad, f_none]}
PAIRS: list[tuple[str, Filter]] = [("p", f_pad), ("l", f_len)]
NUMS: list[Num] = [dbl, lambda x: x / 2]
CHOSEN: Filter = f_pad if len(NUMS) > 1 else f_len


@dataclass
class Filters:
    fs: list[Filter] = field(default_factory=lambda: [f_pad, f_len])


def test_functions_in_module_displays() -> None:
    a = ["5", "6"]
    assert [FILTERS[k](a) for k in ["pad", "len", "none", "first"]] == ["2", 2, None, "5"]
    assert FIRST[0](a) == "2" and FIRST[1](3) == 6.0 and [f(a) for f in SEVERAL] == ["2", 2]
    assert [f(a) for f in NESTED["a"]] == ["2", None] and [(n, f(a)) for n, f in PAIRS] == [("p", "2"), ("l", 2)]
    assert [f(3) for f in NUMS] == [6.0, 1.5] and CHOSEN(a) == "2" and [f(a) for f in Filters().fs] == ["2", 2]
    assert MAYBE is not None
    assert MAYBE(a) == "2"


class Scaler:
    k: int = 2

    def scaled(self) -> list[int]:
        f = lambda xs: [x * self.k for x in xs]
        return f([1, 2]) + f([3])


def test_unannotated_lambdas() -> None:
    split = lambda s: [c.strip() for c in s.strip("|").split("|")]
    parts: list[str] = split("|a | b|")
    assert parts == ["a", "b"] and [p + "?" for p in split("x|y")] == ["x?", "y?"]
    sep = "-"
    join = lambda a, b: sep.join([a, b] + [x.upper() for x in [a, b]])
    assert join("a", "b") == "a-b-A-B" and Scaler().scaled() == [2, 4, 6]
    pairs = lambda n: [(i, str(i)) for i in range(n)]
    assert pairs(2)[1][1] + "!" == "1!" and {i: s for i, s in pairs(2)} == {0: "0", 1: "1"}
    twice = lambda v: v * 2
    assert twice(2) + 1 == 5 and twice("a") == "aa"
    nest = lambda m: [[c + 1 for c in r] for r in m]
    assert nest([[1], [2, 3]])[1][0] + 1 == 4

    def inner() -> list[str]:
        up = lambda ws: [w.upper() for w in ws]
        return up(["q"])

    assert inner() == ["Q"]
    words = lambda s: sorted(set(w.lower() for w in s.split()))
    assert words("B a b") == ["a", "b"]
    outer = lambda s: split(s + "|z")
    assert outer("k")[1].upper() == "Z"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_functions_in_module_displays, test_functions_in_module_displays.__name__)
    registry.add_test_method(test_unannotated_lambdas, test_unannotated_lambdas.__name__)

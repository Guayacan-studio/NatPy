# natpy-test: kind=case expect=run
# summary: int-or-float values through nested ternaries, locals, augmented assignment, comprehensions, keys and float
#   slots; int(s or 0); generator expressions given to Iterator slots (parameters, constructors, returns, ternaries,
#   optional ones); empty yield from; a walrus given a value that is no None
# exercises: 01-type-system/nullability.md, 03-semantics/control-flow.md, 03-semantics/dunder-methods.md
from __future__ import annotations

from collections.abc import Iterator

from test_registry import ITestRegistry


def nested(a: int) -> float:
    k = 1 if a > 2 else 2.5 if a > 1 else 3
    return k * 2


def weigh(xs: list[object]) -> float:
    w = 0.0
    for x in xs:
        w += len(x) if isinstance(x, str) else x if isinstance(x, int) else 0.5
    return w


def kept(v: object) -> float:
    if not isinstance(v, (int, float)):
        return 0
    w = v
    w += 1
    return w * 2


def numbers(vs: list[object]) -> list[float]:
    return [v for v in vs if isinstance(v, (int, float))]


def number_or(v: object, default: float = 0.5) -> float:
    return v if isinstance(v, (int, float)) else default


class Rated:
    rating: float | None

    def __init__(self, r: float | None) -> None:
        self.rating = r


def grown(o: object) -> object:
    if isinstance(o, int):
        o += 1
        o += o
    elif isinstance(o, str):
        o += "x"
        o *= 2
    return o


def test_numbers() -> None:
    assert [nested(1), nested(2), nested(3)] == [6.0, 5.0, 2.0] and weigh([1, "ab", 3.0]) == 3.5
    assert kept(2.5) == 7.0 and kept(True) == 4.0 and kept("x") == 0.0
    assert numbers([1.5, "a", 2]) == [1.5, 2.0] and number_or(1) == 1.0 and number_or("a") == 0.5
    ts = [Rated(1.5), Rated(None), Rated(4.5)]
    assert max(ts, key=lambda t: t.rating or 0).rating == 4.5
    assert [t.rating for t in sorted(ts, key=lambda t: t.rating or 0)] == [None, 1.5, 4.5]
    y = 2.5 if len(ts) > 5 else 0
    y += 1
    assert y == 1.0 and grown(1) == 4 and grown("a") == "axax" and grown(2.5) == 2.5


def test_parsing_a_default() -> None:
    s = ""
    env: dict[str, str] = {"N": " 42 "}
    assert int(s or 0) == 0 and int("5" or 0) == 5 and int(env.get("N") or 7) == 42 and int(env.get("M") or 7.9) == 7
    assert float(s or 0) == 0.0 and float("2.5" if not s else 1) == 2.5
    raised = False
    try:
        int("x" or 0)
    except ValueError as e:
        raised = str(e) == "invalid literal for int() with base 10: 'x'"
    assert raised


def total(it: Iterator[int]) -> int:
    return sum(it)


def optional_total(it: Iterator[int] | None = None) -> int:
    return sum(it) if it else 0


def first[T](it: Iterator[T]) -> T:
    return next(it)


class Source:
    it: Iterator[float]

    def __init__(self, it: Iterator[float]) -> None:
        self.it = it


def pick(flag: bool) -> Iterator[int]:
    a = (x * x for x in range(4))
    b = (x for x in range(10) if x % 5 == 0)
    if len(str(flag)) > 100:
        return a
    return a if flag else b


def nothing() -> Iterator[str]:
    yield from ()


def none_at_all() -> Iterator[str]:
    return iter(())


def test_generator_expressions_as_iterators() -> None:
    assert total(x * x for x in range(4)) == 14 and optional_total(x for x in range(4)) == 6 and optional_total() == 0
    g = (x for x in range(3))
    assert first(g) == 0 and optional_total(g) == 3 and list(g) == []
    assert sum(Source(x for x in range(3)).it) == 3.0 and first(s + "!" for s in ["a", "b"]) == "a!"
    assert list(pick(True)) == [0, 1, 4, 9] and list(pick(False)) == [0, 5] and list(nothing()) == [] and list(none_at_all()) == []


def next_line(it: list[str]) -> str | None:
    return it.pop(0) if it else None


def test_walrus_narrows() -> None:
    line: str | None = " x|y "
    out: list[str] = []
    if line is None or not (line := line.strip()) or line == "z":
        out.append("none")
    else:
        out.extend(line.split("|"))
    src = ["a", " b", " "]
    while (line := next_line(src)) is not None:
        if (line := line.strip()) and line != "b":
            out.append(line.upper())
    assert out == ["x", "y", "A"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_numbers, test_numbers.__name__)
    registry.add_test_method(test_parsing_a_default, test_parsing_a_default.__name__)
    registry.add_test_method(test_generator_expressions_as_iterators, test_generator_expressions_as_iterators.__name__)
    registry.add_test_method(test_walrus_narrows, test_walrus_narrows.__name__)

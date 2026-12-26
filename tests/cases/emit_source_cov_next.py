# natpy-test: kind=case expect=run
# summary: next() of a generator expression with a default that is a call: the outermost iterable runs first, the default
#   always, and the items only up to the one found
# exercises: 03-semantics/control-flow.md
from __future__ import annotations

from collections.abc import Iterator
from test_registry import ITestRegistry


class C:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


def number(log: list[str], n: int) -> int:
    log.append(f"n{n}")
    return n


def source(log: list[str]) -> list[int]:
    log.append("source")
    return [1, 2]


def table(log: list[str]) -> dict[str, int]:
    log.append("table")
    return {"a": 3}


def objects(log: list[str]) -> list[C]:
    log.append("objects")
    return [C(1), C(2)]


def make(log: list[str]) -> C:
    log.append("make")
    return C(8)


def gen(log: list[str]) -> Iterator[int]:
    log.append("gen")
    yield 4


def of_names(log: list[str]) -> list[int]:
    xs = [1, 2, 3]
    cs = [C(1)]
    out = [next((x for x in xs if x > 9), number(log, 7)), next((x for x in xs if x > 1), number(log, 8))]
    out += [next((c for c in cs if c.v > 1), make(log)).v, next((c for c in cs if c.v == 1), make(log)).v]
    out.append(next((x + y for x in xs for y in xs if x + y > 5), number(log, 9)))
    out.append(next((x + y for x in xs for y in xs if x + y > 15), number(log, 10)))
    out += [next(iter(xs), number(log, 11)), next((x for x in xs if x > 7), xs[0] + number(log, 12))]
    return out


def of_calls(log: list[str]) -> list[str]:
    out = [next((k for k in table(log) if k != "a"), str(number(log, 1)))]
    out.append(str(next((x + y for x in source(log) for y in source(log) if x > 1), number(log, 2))))
    out.append(str(next((c for c in objects(log) if c.v > 1), make(log)).v))
    out.append(str(next((c for c in objects(log) if c.v > 5), make(log)).v))
    out.append(str(next((x for x in gen(log)), 5)))
    out.append(str(next((i for i, x in enumerate([5, 6]) if x > 5), number(log, 3))))
    out.append(str(next((v for v in {"b": 2}.values() if v > 5), number(log, 4))))
    out.append(str([next((x for x in source(log) if x > n), number(log, 5)) for n in [0, 5]]))
    return out


def test_next() -> None:
    log: list[str] = []
    assert of_names(log) == [7, 2, 8, 1, 6, 10, 1, 13]
    assert str(log) == "['n7', 'n8', 'make', 'make', 'n9', 'n10', 'n11', 'n12']"
    log.clear()
    assert str(of_calls(log)) == "['1', '3', '2', '8', '4', '1', '4', '[1, 5]']"
    assert str(log) == (
        "['table', 'n1', 'source', 'n2', 'source', 'source', 'objects', 'make', 'objects', 'make', 'gen', 'n3', 'n4', "
        "'source', 'n5', 'source', 'n5']")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_next, test_next.__name__)

# natpy-test: kind=case expect=run
# summary: comprehensions, displays and lambdas take the types of the slot they flow into, wherever displays, branches,
#   operands and arguments carry them; a call whose callee is itself an expression evaluates it first
# exercises: 04-compiler-internals/conversion-ir.md, 03-semantics/functions-and-calls.md
from __future__ import annotations
from collections.abc import Callable, Mapping, Sequence
import csv
import io

from test_registry import ITestRegistry


class S:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class T(S):
    pass


class K:
    b: dict[int, float | None]
    rows: list[list[int | None]]

    def __init__(self, a: list[int | None], b: dict[int, float | None]) -> None:
        self.b = b
        self.rows = [a]

    def add(self, a: list[int | None]) -> int:
        self.rows.append(a)
        return len(self.rows)


def optional_ints(b: list[int | None]) -> int:
    return len(b) + b.count(1)


def optional_floats(b: dict[int, float | None]) -> int:
    return len(b)


def bases(b: list[S]) -> int:
    return sum(s.n for s in b)


def keyword_only(*, b: dict[int, list[int | None]], c: list[object] = [x for x in range(3)]) -> int:
    return len(b) + len(c)


def rows_total(rows: Sequence[Sequence[float]]) -> float:
    return sum(sum(r) for r in rows)


def test_arguments() -> None:
    assert optional_ints([x for x in range(2)]) == 3
    assert optional_floats({x: 1.0 for x in range(2)}) == 2
    assert bases([T(x) for x in range(3)]) + bases(b=[T(x) for x in range(2)]) == 4
    assert keyword_only(b={1: [x for x in range(2)]}) == 4
    k = K([x for x in range(2)], {x: 1.0 for x in range(2)})
    assert k.add([x for x in range(2)]) == 2
    k.b = {x: 2.0 for x in range(3)}
    k.rows[0] = [x for x in range(5)]
    k.rows[0] += [x for x in range(2)]
    k.rows[0].extend([x for x in range(2)])
    k.rows.insert(0, [x for x in range(1)])
    assert [len(r) for r in k.rows] == [1, 9, 2] and len(k.b) == 3
    assert rows_total([[float(i * j) for j in range(3)] for i in range(3)]) == 9.0


def test_declarations() -> None:
    a: list[S | None] = [T(x) for x in range(2)]
    b: dict[int, S | None] = {x: T(x) for x in range(2)}
    c: set[S | None] = {T(x) for x in range(2)}
    assert len(a) + len(b) + len(c) == 6
    d: dict[int, list[int | None]] = {1: [x for x in range(2)]}
    e: list[list[int | None]] = [[x for x in range(2)], [None]]
    f: tuple[list[S], list[int | None]] = ([T(x) for x in range(2)], [x for x in range(2)])
    assert d[1] == [0, 1] and e[1][0] is None and len(f[0]) + len(f[1]) == 4
    g: list[list[int | None]] = [[y for y in range(2)] for x in range(2)]
    h: dict[int, list[object]] = {x: [y for y in range(2)] for x in range(2)}
    i: dict[int, list[int | None]] = {x: [x, 2] for x in range(2)}
    j: dict[int, dict[int, float | None]] = {x: {y: 1.0 for y in range(2)} for x in range(2)}
    assert g == [[0, 1], [0, 1]] and len(h[0]) == 2 and i[1] == [1, 2] and j[1][1] == 1.0


def test_covariant_views() -> None:
    a: Mapping[str, Sequence[int]] = {str(x): [y for y in range(x)] for x in range(3)}
    b: Mapping[str, int | None] = {str(x): x for x in range(2)}
    c: Sequence[Sequence[S]] = [[T(x)] for x in range(2)]
    d: dict[str, Sequence[S]] = {str(x): [T(x)] for x in range(2)}
    e: Sequence[Sequence[int]] = [range(2), [5]]
    assert len(a["2"]) == 2 and b["1"] == 1 and c[1][0].n == 1 and d["1"][0].n == 1 and e[0][1] == 1


def branches(q: bool, given: list[int | None] | None) -> list[int | None]:
    z: list[int | None] = [None]
    if q:
        z = [x for x in range(2)]
    z += [x for x in range(2)] if q else [None]
    return given or z


def test_branches_and_sums() -> None:
    assert branches(True, None) == [0, 1, 0, 1] and branches(False, []) == [None, None]
    wide: list[int | None] = [None]
    assert wide + [x for x in range(2)] == [None, 0, 1]
    objects: list[S] = [S(1)]
    assert len(objects + [T(x) for x in range(2)]) == 3
    print([[], [[]]], [{}])


def test_tuple_keys_and_overloads() -> None:
    d: dict[tuple[str, int | None], int] = {("a", None): 1, ("b", 2): 3}
    assert d[("a", None)] == 1 and d["b", 2] == 3
    d["c", None] = 5
    assert d[("c", None)] == 5
    out = io.StringIO()
    csv.writer(out).writerows([[1, 2], [3, 4]])
    assert out.getvalue() == "1,2\r\n3,4\r\n"


class Table:
    ops: dict[str, Callable[[int, int], int]]
    one: Callable[[int], int]

    def __init__(self) -> None:
        self.ops = {"add": lambda a, b: a + b, "max": lambda a, b: max(a, b)}
        self.one = lambda v: sum(v * q for q in range(3))

    def run(self, op: str) -> int:
        return self.ops[op](2, 3)


OPS: dict[str, Callable[[int], int]] = {"inc": lambda q: q + 1}


def every(row: tuple[str, int], *tests: Callable[[tuple[str, int]], bool]) -> bool:
    return all(t(row) for t in tests)


def test_lambdas_in_slots() -> None:
    t = Table()
    assert t.run("add") + t.run("max") + t.one(2) + OPS["inc"](1) == 16
    t.ops["min"] = lambda a, b: min(a, b)
    assert t.ops["min"](4, 3) == 3
    fs: list[Callable[[int], int]] = [lambda v: sum(v * q for q in range(3))]
    fs += [lambda v: len([x for x in range(v)])]
    assert [f(2) for f in fs] == [6, 2]
    assert every(("a", 3), lambda r: r[1] > 0, lambda r: r[0] == "a")
    double = lambda v: v * 2  # noqa: E731
    assert [double(i) for i in range(3)] == [0, 2, 4]


class Adder:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __call__(self, x: int, y: int = 1) -> int:
        return self.n + x * y


def pick(log: list[str], n: int) -> Callable[[int], list[int]]:
    log.append(f"pick {n}")
    return lambda k: [k] * n


def noted(log: list[str], n: int) -> int:
    log.append(f"arg {n}")
    return n


def noted_twice(x: int) -> int:
    return x * 2


class Shop:
    @property
    def discount(self) -> Callable[[float], float]:
        return lambda price: price * 0.5


def test_calls_of_values() -> None:
    assert Shop().discount(3.0) == 1.5
    fs: list[Callable[[int], int]] = [noted_twice]
    assert fs[0](5) == 10
    assert Adder(1)(2) == 3 and Adder(1)(y=2, x=3) == 7
    log: list[str] = []
    assert pick(log, 2)(noted(log, 5)) == [5, 5] and log == ["pick 2", "arg 5"]
    assert sum(y for y in pick(log, 3)(3)) == 9
    adders = [Adder(1), Adder(2)]
    assert adders[1](10) == 12


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_arguments, test_arguments.__name__)
    registry.add_test_method(test_declarations, test_declarations.__name__)
    registry.add_test_method(test_covariant_views, test_covariant_views.__name__)
    registry.add_test_method(test_branches_and_sums, test_branches_and_sums.__name__)
    registry.add_test_method(test_tuple_keys_and_overloads, test_tuple_keys_and_overloads.__name__)
    registry.add_test_method(test_lambdas_in_slots, test_lambdas_in_slots.__name__)
    registry.add_test_method(test_calls_of_values, test_calls_of_values.__name__)

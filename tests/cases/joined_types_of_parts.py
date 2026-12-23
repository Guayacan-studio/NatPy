# natpy-test: kind=case expect=run
# summary: the type the parts of a display, a ternary, an `or` or a comprehension have together when a None, an empty
#   display, a range or a tuple of other items is among them
# exercises: 02-runtime-library/collections.md, 02-runtime-library/tuple.md, 01-type-system/nullability.md, 01-type-system/generics.md
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
from enum import Enum

from test_registry import ITestRegistry


class Shape:
    n: int = 1


class Sq(Shape):
    pass


class Circ(Shape):
    pass


class Color(Enum):
    RED = 1
    BLUE = 2


class Holder:
    shape: Shape | None = None
    f: Callable[[int], int] | None = None


def flag(b: bool = True) -> bool:
    return b


def inc(i: int) -> int:
    return i + 1


def maybe_int(some: bool = True) -> int | None:
    return 3 if some else None


def nested() -> tuple[int, tuple[str | None, float]]:
    return (1, (None, 2.0))


def names() -> tuple[str | None, ...]:
    return ("a", None)


def shaped() -> tuple[Shape, str | None]:
    return (Sq(), None)


def ident[T](x: T) -> T:
    return x


def same[T](x: T, y: T) -> list[T]:
    return [x, y]


def test_ternary_of_tuples_with_none() -> None:
    assert (1, (None, 2.0)) in [nested()]
    assert ((1, (None, 2.0)) if flag() else (2, ("k", 0.5))) in [nested(), nested()]
    assert ((1, (None, 2.0)) if flag() else (2, ("k", 0.5))) == nested()
    assert not ((1, (None, 2.0)) if flag(False) else (2, ("k", 0.5))) == nested()
    assert nested() == ((1, (None, 2.0)) if flag() else (2, ("k", 0.5)))
    v = ("a", None) if flag() else None
    assert v is not None and v[0] == "a" and v[1] is None and str(v) == "('a', None)"
    w = [("a", None)] if flag() else [("b", 2), ("c", None)]
    assert str(w) == "[('a', None)]"
    w = [("d", 4)]
    assert w[0][1] == 4
    x = ("a", None) if flag(False) else ("b", 1) if flag() else ("c", 2)
    assert x == ("b", 1)
    y = (None, 1) if flag() else ("a", None)
    assert y[0] is None and y[1] == 1
    z = (Sq(), 1) if flag() else (Circ(), None)
    assert z[0].n == 1 and z[1] == 1


def test_a_nullable_arm_stays_nullable() -> None:
    h = Holder()
    v = (Shape() if flag(False) else h.shape, "t")
    assert v[0] is None and v[1] == "t"
    w = (None if flag() else False, "t")
    assert w[0] is None
    x = [(maybe_int(), 1)[0]]
    assert x[0] == 3
    y = [maybe_int(False)]
    assert y[0] is None
    src: list[tuple[str, int | None]] = [("a", 2), ("b", None)]
    hi = maybe_int(False)
    rows: list[tuple[str, int | None]] = [(n, k if k is not None else hi) for n, k in src]
    assert rows == [("a", 2), ("b", None)]
    fs: list[Callable[[int], int] | None] = []
    fs.append(inc if flag(False) else h.f)
    fs.append(inc if flag() else h.f)
    g = fs[1]
    assert fs[0] is None and g is not None and g(1) == 2
    a = inc if flag(False) else h.f
    assert a is None
    h.f = inc
    b = h.f
    a, b = b, a
    assert a is not None and a(1) == 2 and b is None


def test_displays_with_none() -> None:
    v = {"k": ("x", None)}
    assert v["k"][0] == "x" and v["k"][1] is None
    w = {"k": ("x", None), "l": ("y", 2)}
    assert w["l"][1] == 2
    x = [None for _ in range(2)]
    assert len(x) == 2 and x[0] is None
    y = [("a", None) for _ in range(2)]
    assert str(y) == "[('a', None), ('a', None)]"
    z = [[None], [1]]
    assert z[0][0] is None and z[1][0] == 1
    z[1].append(None)
    assert str(z) == "[[None], [1, None]]"
    p, q = ("a", None), [("b", None)]
    assert p[1] is None and q[0][0] == "b"
    s = [s for s in [(Circ(), "a"), shaped()] if s is not None]
    assert [t[1] for t in s] == ["a", None] and s[0][0].n == 1
    assert [i for i in (1, None, 3)] == [1, None, 3]
    assert [k for k, _ in (("a", None), ("b", 1))] == ["a", "b"]
    m = [(1, "a"), (2.5, "b")]
    assert m[0][1] == "a" and str(m) == "[(1, 'a'), (2.5, 'b')]"


def test_empty_displays_among_others() -> None:
    v = {"a": [1], "b": []} if flag() else {"c": []}
    assert sorted(v.items()) == [("a", [1]), ("b", [])]
    v["b"].append(2)
    assert v["b"] == [2]
    w = [[], [1]] if flag() else [[]]
    w[0].append(5)
    assert w == [[5], [1]]
    x = [[]] if flag() else [["a"]]
    x[0].append("b")
    assert x == [["b"]]
    y = [([], 1), (["a"], 2)]
    y[0][0].append("c")
    assert y == [(["c"], 1), (["a"], 2)]


def test_tuples_and_sequences() -> None:
    n: Sequence[str | None] = ["a", None] if flag() else ("x", None)
    assert list(n) == ["a", None]
    n = ["a", None] if flag(False) else ("x", None)
    assert list(n) == ["x", None]
    x = names()
    v: tuple[str | None, ...] = (None,) if flag(False) else (x and names())
    assert v == ("a", None)
    v = (None,) if flag() else (x and names())
    assert len(v) == 1 and v[0] is None
    w = x and names()
    assert w == ("a", None)
    u = x if flag(False) else ("b", None, "c")
    assert len(u) == 3 and u[2] == "c" and u[1] is None
    q: list[Sequence[str | None]] = [("x", None), ["a", None]]
    assert q[0][1] is None and q[1][0] == "a"
    r = range(3) if flag() else [1]
    assert list(r) == [0, 1, 2] and len(r) == 3
    i: Iterable[int] | None = range(3) if flag(False) else [1]
    assert i is not None and list(i) == [1]
    i = range(2) if flag() else [1]
    assert i is not None and list(i) == [0, 1]


def test_type_arguments_from_none() -> None:
    a = ident(None if flag() else ["a"])
    assert a is None
    assert ident(None if flag(False) else ["a"]) == ["a"]
    assert [z is None for z in map(lambda s: Color.RED if s else None, [1, 0])] == [False, True]
    p = same(("a", None), ("b", 1))
    assert p[0][1] is None and p[1][1] == 1
    assert sorted([(1, None), (0, None)])[0][0] == 0


G: tuple[str, int | None] | None = None
I: Iterable[int] = [1]
S: Sequence[str | None] = ()
O: object = 1
F: Callable[[], int] | None = None
L: list[int | None] = []


def seven() -> int:
    return 7


def test_module_variables_are_slots() -> None:
    global G, I, S, O, F, L
    G = None if flag(False) else ("a", None)
    assert G == ("a", None)
    I = range(3)
    assert list(I) == [0, 1, 2]
    S = ("a", None)
    F = seven
    L = [None, 1]
    assert len(S) == 2 and F is not None and L[0] is None
    I, S, O = range(4), ["b", None], "s"
    F, L = None, []
    assert list(I)[-1] == 3 and S[0] == "b" and O == "s" and F is None and L == []


class Cell[T]:
    f: list[T | None]

    def __init__(self, f: list[T | None]) -> None:
        self.f = f

    def m(self, o: list[T | None]) -> list[T | None]:
        return o


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def map[U](self, f: Callable[[T], U]) -> Box[U]:
        return Box(f(self.v))


def in_a_generic[T](a: T) -> tuple[int, int]:
    h = Cell([a, None])
    b: Box[list[T | None]] = Box([None])
    b.v.append(a)
    return len(h.m([None])), len(b.v)


def gen(n: int) -> Iterator[int]:
    yield from range(n)


def test_displays_in_a_generic() -> None:
    assert in_a_generic("a") == (1, 2) and in_a_generic(1) == (1, 2)
    q = Box(1).map(lambda _: inc)
    f = q.v
    assert f(1) == 2
    v: list[Iterator[int]] = []
    v.append(gen(2))
    v.insert(0, gen(3))
    d: dict[str, Iterator[int]] = {}
    d.setdefault("b", gen(4))
    assert list(v[0]) == [0, 1, 2] and list(v[1]) == [0, 1] and len(list(d["b"])) == 4


def count_shapes(*xs: Shape | None, **named: Shape | None) -> int:
    return len(xs) + len(named)


def test_starred_and_collected_parts() -> None:
    v = [("b", 2), *[("a", None)]]
    assert str(v) == "[('b', 2), ('a', None)]"
    assert str((1, *(None, 2))) == "(1, None, 2)" and str([*(1, None), "a"]) == "[1, None, 'a']"
    assert [*[None], 1] == [None, 1] and [1] + [None] == [1, None]
    assert str([("a", None)] + [("b", 1)]) == "[('a', None), ('b', 1)]"
    assert (1, "a", None)[1:] == ("a", None) and (1, None) * 2 == (1, None, 1, None)
    x: Shape | None = Circ()
    assert count_shapes(x or None, Circ()) == 2 and count_shapes(a=None, b=Circ()) == 2


def test_equality_with_none_items() -> None:
    assert shaped()[1] is None and names() == ("a", None) and ("a", None) in [("b", 1), ("a", None)]
    pair: tuple[str, int | None] = ("a", None)
    assert pair in [("a", None)] and pair in (("a", None), ("b", 3)) and pair not in {("a", 1)}
    assert [pair] == [("a", None)] and ("a", None) == pair and pair != ("a", 1) and {pair: 1}[("a", None)] == 1


def nullable_pairs[T](a: T, b: T | None) -> list[tuple[T, T | None]]:
    v = [(a, b), (a, None)]
    v.append((a, None) if flag() else (a, b))
    return v


def one(i: int) -> str:
    return "one"


def pick(b: bool) -> Callable[[int], object]:
    g: Callable[[int], int] = lambda i: i + 1
    return one if b else g


def make(b: bool) -> Callable[[int], object]:
    return str if b else Box


def apply[U](f: Callable[[int], U]) -> U:
    return f(1)


def test_functions_and_constructors() -> None:
    assert nullable_pairs("x", None) == [("x", None)] * 3 and nullable_pairs(1, 2) == [(1, 2), (1, None), (1, None)]
    fs = [lambda: (1, None), lambda: (2, None)]
    assert fs[1]() == (2, None) and list(map(lambda s: (s, None), ["a"])) == [("a", None)]
    assert apply(lambda _: {"b": []}) == {"b": []} and apply(lambda _: []) == []
    assert pick(True)(1) == "one" and pick(False)(1) == 2
    assert make(True)(3) == "3" and [b.v for b in map(Box, ["a", "b"])] == ["a", "b"]
    f: Callable[[], Box[str | None]] = lambda: Box(None)
    g: Callable[[int], Box[int]] = Box
    assert f().v is None and g(4).v == 4


def test_loops_that_reuse_a_name() -> None:
    seen: list[str] = []
    for i in range(2):
        for x in [1, 2]:
            seen.append(str(x + i))
        for x in ["a"]:
            seen.append(x)
    if len(seen) == 0:
        y = 1
        seen.append(str(y))
    for y in ["b"]:
        seen.append(y)
    assert seen == ["1", "2", "a", "2", "3", "a", "b"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_ternary_of_tuples_with_none, test_ternary_of_tuples_with_none.__name__)
    registry.add_test_method(test_a_nullable_arm_stays_nullable, test_a_nullable_arm_stays_nullable.__name__)
    registry.add_test_method(test_displays_with_none, test_displays_with_none.__name__)
    registry.add_test_method(test_empty_displays_among_others, test_empty_displays_among_others.__name__)
    registry.add_test_method(test_tuples_and_sequences, test_tuples_and_sequences.__name__)
    registry.add_test_method(test_type_arguments_from_none, test_type_arguments_from_none.__name__)
    registry.add_test_method(test_module_variables_are_slots, test_module_variables_are_slots.__name__)
    registry.add_test_method(test_displays_in_a_generic, test_displays_in_a_generic.__name__)
    registry.add_test_method(test_starred_and_collected_parts, test_starred_and_collected_parts.__name__)
    registry.add_test_method(test_equality_with_none_items, test_equality_with_none_items.__name__)
    registry.add_test_method(test_functions_and_constructors, test_functions_and_constructors.__name__)
    registry.add_test_method(test_loops_that_reuse_a_name, test_loops_that_reuse_a_name.__name__)

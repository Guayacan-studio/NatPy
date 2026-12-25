# natpy-test: kind=case expect=run
# summary: Targets of assignments, loops and unpackings keep the slot they were declared with, whatever the value is: None first, native closures, lists inside a tuple display, reversed tuples
# exercises: 03-semantics/control-flow.md, 02-runtime-library/tuple.md, 01-type-system/nullability.md
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass

from test_registry import ITestRegistry


class C:
    x: int
    n: object | None

    def __init__(self, x: int = 0) -> None:
        self.x = x
        self.n = None


class D(C):
    pass


def gen(n: int) -> Iterator[int]:
    yield n
    yield n + 1


def none_first(t: tuple[int, str], i: int) -> str:
    a = None
    a, b = t
    c = None
    if i:
        (c := i)
    d = e = None
    [d, e] = 1, "x"
    f = None
    f = None
    f = i
    return f"{a}{b}{c}{d}{e}{f}"


def none_before_a_loop(looped: bool) -> int | None:
    x = None
    if looped:
        for x in [1, 2]:
            pass
    return x


def test_none_before_a_loop() -> None:
    assert none_before_a_loop(True) == 2
    assert none_before_a_loop(False) is None


def test_none_first() -> None:
    assert none_first((1, "s"), 5) == "1s51x5"
    assert none_first((1, "s"), 0) == "1sNone1x0"


def test_displays_into_slots() -> None:
    c = C()
    xs = [1, 2, 3]
    ys: list[list[int]] = [[1], [2]]
    xs[0:1], c.n = [7, 8], 4
    assert xs == [7, 8, 2, 3] and c.n == 4
    [a, [b, xs[0]]] = 1, (2, 3)
    [a, [b, xs[1]]] = 4, [5, 6]
    assert (a, b, xs[0], xs[1]) == (4, 5, 3, 6)
    ys[0:1], xs[0] = [[]], 9
    assert ys == [[], [2]] and xs[0] == 9
    p, q = r = 1, 2
    assert p + q == 3 and r == (1, 2)
    f = g = lambda: 3
    assert f() + g() == 6
    c.x, xs[0] = *(5, 6),
    assert c.x == 5 and xs[0] == 6


def test_starred_targets() -> None:
    a, *b = 1, None, None
    assert a == 1 and len(b) == 2 and b[0] is None
    (c, *d), e = [1, 2, 3], 4
    assert d == [2, 3] and c + e == 5
    f, *g = 1,
    assert f == 1 and len(g) == 0


def test_an_unpacked_list_is_viewed() -> None:
    many: Iterable[C] = []
    t: tuple[list[D], int] = ([D(2)], 1)
    many, n = t
    assert [c.x for c in many] == [2] and n == 1


def first_kinds(o: object, p: object | None, c: C, d: int | None, xs: list[int], f: float) -> str:
    out = ""
    for o in (1, "a", 2.5):
        out += str(o)
    for p in (1, None):
        out += str(p)
    for c in (D(3), C(4)):
        out += str(c.x)
    for d in (1, None):
        out += str(d)
    for xs in ([1], [2]):
        out += str(xs[0])
    for f in (1.5, 2.5):
        out += str(f)
    return out


def test_loops_into_declared_names() -> None:
    assert first_kinds(0, 0, C(), 0, [], 0.5) == "1a2.51None341None121.52.5"


def test_loops_over_displays() -> None:
    sizes: list[int] = []
    for xs in ([], [3]):
        sizes.append(len(xs))
    for y in (None, None):
        sizes.append(0 if y is None else 1)
    for z in (gen(1), gen(5)):
        sizes.append(sum(z))
    assert sizes == [0, 1, 0, 0, 3, 11]


def test_static_slices_of_tuples() -> None:
    t = (1, "a", 2.5)
    assert t[::-1] == (2.5, "a", 1)
    assert t[2:0:-1] == (2.5, "a")
    assert t[-9:2] == (1, "a")
    assert t[+1:] == ("a", 2.5)
    assert t[~0:] == (2.5,)
    assert t[-1:-4:-2] == (2.5, 1)
    assert t[-1] == 2.5 and t[+1] == "a"


def test_closures_in_a_loop() -> None:
    kept: list[Callable[[], int]] = []
    out: list[int] = []
    d = {"a": 1}
    for i in range(2):
        only_called = lambda: i + 1
        out.append(only_called())
        g = h = lambda: 4
        out.append(g() + h())
        loose = lambda: 3
        kept.append(loose)
        e = {**d, "b": 2}

        def k(a: int, *, b: int, c: int = 1) -> int:
            return a + b + c

        out.append(k(1, b=len(e)))
    assert out == [1, 8, 4, 2, 8, 4]
    assert [f() for f in kept] == [3, 3]


counter: int = 1


def test_a_global_of_a_loop() -> None:
    for i in range(3):
        global counter
        counter += i
    assert counter == 4


@dataclass(frozen=True)
class Key:
    a: int


def test_walruses_read_their_target_back() -> None:
    o: object = 1
    i = 5
    assert (o := i) == 5
    x: float = 0.5
    assert str((x := i)) == "5.0" or str((x := i)) == "5"
    assert {(k := Key(1)): 2}[k] == 2


def inc(n: int) -> int:
    return n + 1


def dec(n: int) -> int:
    return n - 1


def test_functions_into_declared_names() -> None:
    f: Callable[[int], int] = inc
    f, g = dec, inc
    assert f(3) == 2 and g(3) == 4


def test_displays_of_none_slots() -> None:
    assert [(1, None)] != [] and [(1, None)] == [(1, None)] and {"a": (1, None)} != {"a": (2, None)}


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_none_before_a_loop, test_none_before_a_loop.__name__)
    registry.add_test_method(test_none_first, test_none_first.__name__)
    registry.add_test_method(test_displays_into_slots, test_displays_into_slots.__name__)
    registry.add_test_method(test_starred_targets, test_starred_targets.__name__)
    registry.add_test_method(test_an_unpacked_list_is_viewed, test_an_unpacked_list_is_viewed.__name__)
    registry.add_test_method(test_loops_into_declared_names, test_loops_into_declared_names.__name__)
    registry.add_test_method(test_loops_over_displays, test_loops_over_displays.__name__)
    registry.add_test_method(test_static_slices_of_tuples, test_static_slices_of_tuples.__name__)
    registry.add_test_method(test_closures_in_a_loop, test_closures_in_a_loop.__name__)
    registry.add_test_method(test_a_global_of_a_loop, test_a_global_of_a_loop.__name__)
    registry.add_test_method(test_walruses_read_their_target_back, test_walruses_read_their_target_back.__name__)
    registry.add_test_method(test_functions_into_declared_names, test_functions_into_declared_names.__name__)
    registry.add_test_method(test_displays_of_none_slots, test_displays_of_none_slots.__name__)

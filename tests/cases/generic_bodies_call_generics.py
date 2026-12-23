# natpy-test: kind=case expect=run
# summary: a generic body calls generics whose type parameters have the names of its own, and builds displays of its own T
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence

from test_registry import ITestRegistry


class Shape:
    pass


class Square(Shape):
    pass


class Box[T]:
    v: T
    opt: T | None
    items: list[T]

    def __init__(self, v: T, opt: T | None = None) -> None:
        self.v = v
        self.opt = opt
        self.items = [v]

    def push(self, *vs: T) -> Box[T]:
        self.items.extend(vs)
        return self

    def map[U](self, f: Callable[[T], U]) -> Box[U]:
        return Box(f(self.v))


class Holder[T]:
    f: list[T | None]

    def __init__(self, f: list[T | None]) -> None:
        self.f = f


def flag(b: bool = True) -> bool:
    return b


def ident[T](x: T) -> T:
    return x


def pick[T](x: T | None, d: T) -> T:
    return d if x is None else x


def pair[T](x: T, y: T) -> list[T]:
    return [x, y]


def with_none[T](a: T) -> list[T | None]:
    return [a, None]


def maybe[T](a: T) -> T | None:
    return a


def show(x: object | None) -> str:
    return repr(x)


def inc(i: int) -> int:
    return i + 1


def map_named_alike[U](a: U) -> str:
    b = Box(a)
    return show(b.map(lambda x: 1).v) + show(b.map(lambda x: x).v) + show(b.map(lambda x: [x]).v)


def arguments_of_own_parameter[T](a: T, b: T) -> str:
    bb: Box[list[T | None]] = Box(with_none(a), [None])
    bb.push(with_none(b) or [None], [None], [a, None])
    x = with_none(a)
    out = show(bb.items) + show(Holder(f=(x or [None])).f) + show((x and [None]))
    nested = Box((a, b))
    pairs: tuple[tuple[T, T], ...] = (nested.v, (b, a))
    return out + show(pairs)


def augmented[T](a: T, b: T) -> str:
    v: list[Box[T] | None] = []
    v += [Box(a)]
    w: list[Iterable[T]] = []
    w += [[a]]
    w += [(a, b)]
    its: list[Iterator[T]] = []
    its.insert(0, (z for z in [b, a]))
    return show(len(v)) + show([list(z) for z in w]) + show(list(its[0]))


def tuples_of_own_parameter[T](a: T, b: T) -> str:
    out = ""
    for z in (a, maybe(b), None):
        out += show(z)
    joined = [[a], (a, b), ()]
    for s in joined:
        out += show(list(s))
    return out


def slots_of_own_parameter[T](a: T, b: T) -> str:
    c: Callable[[list[tuple[str, T]]], list[tuple[str, T]]] = lambda s: s
    boxes: list[Box[T]] = []
    boxes.insert(0, Box(a))
    boxes.insert(0, Box(b))
    its: tuple[Iterator[T], ...] = (iter([a]) if flag() else (z for z in [b]), (z for z in [b, a]))
    return show(c([])) + show(c([("a", a)])) + show([x.v for x in boxes]) + show([list(i) for i in its])


def callables[T](a: T, b: T) -> str:
    fs: list[Callable[[T], T]] = [ident, lambda s: s, *[ident]]
    none: list[Callable[[T], bool]] = []
    first = next(iter(none), (lambda s: s == b) if flag() else (lambda s: s == a))
    k = pick(None, fs[0])
    k2 = pick(fs[0], lambda s: s)
    ks = pair([fs[2]], [lambda s: s])
    return show(first(a)) + show(first(b)) + show(k(a)) + show(k2(b)) + show(ks[1][0](a)) + show([f(b) for f in fs])


def test_same_named_parameters() -> None:
    assert map_named_alike(5) == "15[5]" and map_named_alike("a") == "1'a'['a']"
    out = "[[1, None], [2, None], [None], [1, None]][1, None][None]((1, 2), (2, 1))"
    assert arguments_of_own_parameter(1, 2) == out
    assert "['p', None]" in arguments_of_own_parameter("p", "q")
    assert augmented(1, 2) == "1[[1], [1, 2]][2, 1]" and augmented("a", "b") == "1[['a'], ['a', 'b']]['b', 'a']"
    assert tuples_of_own_parameter(1, 2) == "12None[1][1, 2][]"
    assert tuples_of_own_parameter("a", "b") == "'a''b'None['a']['a', 'b'][]"
    assert slots_of_own_parameter(1, 2) == "[][('a', 1)][2, 1][[1], [2, 1]]"
    assert field_call(3, inc) == 4
    assert callables(1, 2) == "FalseTrue121[2, 2, 2]"


# A type parameter that only a None binds is `_NoneType`.
def test_none_alone_binds_a_parameter() -> None:
    v = [Box(None)]
    assert show(v[0].v) == "None" and {"k": Box(None)}["k"].v is None
    w: list[Box[int | None]] = [Box(3), *[Box(None)]]
    assert [b.v for b in w] == [3, None]
    empty: list[int] = pick(None, [])
    assert len(empty) == 0 and len(pick(None, {})) == 0
    if (open_slot := ("b", None)) is not None:
        assert open_slot[1] is None
    floats: list[float | None] = []
    floats.extend([None, 2.5])
    assert floats == [None, 2.5]


def test_functions_where_a_callable_is_wanted() -> None:
    none: list[Callable[[int], int]] = []
    assert next(iter(none), inc)(3) == 4 and next(iter(none), lambda q: q + 7)(3) == 10
    x: tuple[str, Callable[[int], int]] = ("i", inc)
    y = x if flag(False) else ("l", lambda z: z - 1)
    w = ("l", lambda z: z - 1) if flag() else x
    xs: list[Callable[[int], int]] = [inc, *[lambda q: q * 9]]
    assert y[1](5) == 4 and w[1](5) == 4 and (xs and [lambda z: z + 3])[0](4) == 7 and xs[1](2) == 18
    d = {"a": inc} if flag(False) else {"b": lambda z: z * z}
    assert d["b"](5) == 25
    assert pair(inc, lambda s: s * 3)[1](4) == 12 and pair(lambda s: s * 3, inc)[0](4) == 12


# A tuple next to another container is the `Sequence` of its items, or an object where the parts share no such class.
def test_tuples_next_to_other_containers() -> None:
    v = [(1, 2), [3], ()]
    total = 0
    for s in v:
        total += sum(s) + len(s)
    assert total == 9 and repr(v) == "[(1, 2), [3], ()]"
    assert repr([(1, 2), [3], "ab"]) == "[(1, 2), [3], 'ab']"
    d = {"a": (1, "x"), "b": [None]}
    assert repr(d["a"]) == "(1, 'x')"
    rows: Sequence[int] = [[4], (5, 6)][1]
    assert rows[1] == 6
    gens: list[tuple[str, Iterator[int]]] = [("a", (i * i for i in range(3)))]
    assert [list(g) for _, g in gens] == [[0, 1, 4]]


class Circle(Shape):
    pass


def class_values(k: type[Square]) -> type[Shape] | None:
    return k


# `type[Square]` into a `type[Shape] | None`.
def test_class_values_into_nullable_slots() -> None:
    b: Box[type[Shape]] = Box(Circle, Square)
    k: type[Square] = Square
    b = Box(k, k)
    b.opt = k
    assert b.v is Square and b.opt is Square
    xs: list[type[Shape] | None] = [k, None, Circle]
    xs.append(k)
    xs.insert(0, Circle)
    makers: list[Callable[[int], object]] = []
    makers.insert(0, str)
    makers.insert(0, Box)
    assert makers[1](3) == "3"
    d: dict[str, type[Shape] | None] = {"a": k}
    d["b"] = k
    t: tuple[type[Shape] | None, int] = (k, 1)
    assert [x is Square for x in xs] == [False, True, False, False, True] and d["b"] is Square
    assert t[0] is Square and class_values(k) is Square


def kind[T](x: T) -> str:
    if isinstance(x, int):
        return "int"
    if isinstance(x, (float, Shape)):
        return "float or shape"
    return "str" if isinstance(x, str) else "other"


def same_if_int[T](x: T, y: T) -> T:
    if isinstance(x, int):
        return x
    return y


def test_isinstance_of_a_type_parameter() -> None:
    n: int | None = None
    assert [kind(3), kind("a"), kind(2.5), kind(Square()), kind([1]), kind(n)] == [
        "int", "str", "float or shape", "float or shape", "other", "other"]
    assert same_if_int(3, 4) == 3 and same_if_int("a", "b") == "b"
    ob: object | None = Holder([None]).f[0]
    assert ob is None


def or_inc(c: Callable[[int], int] | None) -> int:
    v = c or inc
    w: Callable[[int], object] = c or inc
    assert (c and inc) is None or c is not None
    return v(1) + (c or inc)(2) + (3 if w(3) == v(3) else 0)


def test_a_function_is_an_operand() -> None:
    assert or_inc(None) == 8 and or_inc(lambda q: q * 50) == 153


def widths[T](*r: Box[T | None]) -> int:
    return len(r)


def any_of[T](v: T, *ps: Callable[[T], bool]) -> bool:
    return any(p(v) for p in ps)


def positive(n: int) -> bool:
    return n > 0


def last[T](f: Callable[[T, T], T], xs: list[T], start: T) -> T:
    out = start
    for x in xs:
        out = f(out, x)
    return out


class Test[T]:
    f: Callable[[T], bool]

    def __init__(self, f: Callable[[T], bool]) -> None:
        self.f = f


def branch_binds[Q](a: Q, b: Q) -> tuple[Q, bool]:
    x: Callable[[Q], bool] = lambda s: s == b
    picked = last(lambda p, q: q, [(lambda: a), (lambda: b) if flag() else (lambda: a)], (lambda: a))
    return picked(), Test(f=(x if flag(False) else (lambda s: s == a))).f(a)


def test_branches_that_type_themselves() -> None:
    assert branch_binds(1, 2) == (2, True) and branch_binds("a", "b") == ("b", True)


def test_items_of_varargs() -> None:
    x: Box[int | None] = Box(3)
    assert widths(x, Box(None)) == 2 and widths(Box(None), x) == 2
    assert any_of(-4, positive, lambda n: n < -3)


def callback_choice(low: bool) -> Iterator[Callable[[int], bool]]:
    yield (lambda n: n < 0) if low else (lambda n: n > 0)


def test_items_of_next_and_yield() -> None:
    its: list[Iterable[int]] = []
    assert list(next(iter(its), range(3))) == [0, 1, 2] and list(next((q for q in its), (4, 5))) == [4, 5]
    floats: list[float] = [1.5]
    objects: list[object] = []
    assert repr(next(iter(floats[1:]), 1)) == "1" and repr(next(iter(floats), 1)) == "1.5"
    assert next(iter(objects), 3) == 3 and next(iter([3]), "x") == 3
    assert [f(-1) for f in callback_choice(True)] == [True] and [f(-1) for f in callback_choice(False)] == [False]
    boxed = Box([ident_text][0])
    assert boxed.v("a") == "a"


def ident_text(s: str) -> str:
    return s


def field_call[T](a: T, f: Callable[[T], T]) -> T:
    return Box(f).v(a)


def test_starred_targets_take_displays() -> None:
    (a, *m, b) = 1, [2], [3], ([4], 5)
    assert a == 1 and m == [[2], [3]] and b == ([4], 5)


def same_items[T](a: T, b: T) -> list[bool]:
    x: T | None = a
    y: T | None = b if flag() else None
    held = Box(y)
    return [x == y, held.v == y, held.v != a, None == y]


class Oops(ValueError):
    pass


def test_optional_values() -> None:
    assert same_items(1, 1) == [True, True, False, False] and same_items("a", "b") == [False, True, True, False]
    v: Iterable[int] | None = range(3)
    w: Shape | None = None if flag(False) else None
    errors: list[ValueError | None] = []
    assert v is not None and list(v) == [0, 1, 2] and w is None and str(next(iter(errors), Oops("m"))) == "m"


def or_default[T](x: T | None, d: T) -> T:
    return d if x is None else x


def defaults[T](a: T, z: T | None) -> bool:
    return or_default(None, z) == z and or_default(z, a) is not None


def through_a_branch[T](a: T) -> list[str]:
    def shown(f: Callable[[T], T] | None = None) -> str:
        return "none" if f is None else str(f(a))

    return [shown(ident if flag() else (lambda v: v)), shown()]


def counted(n: int) -> Iterator[int]:
    yield from range(n)


def test_nones_branches_and_swaps() -> None:
    assert defaults(1, None) and defaults(1, 2) and through_a_branch("a") == ["a", "none"] and through_a_branch(2) == ["2", "none"]
    first = counted(3)
    second = iter([7])
    first, second = second, first
    assert list(first) == [7] and list(second) == [0, 1, 2]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_same_named_parameters, test_same_named_parameters.__name__)
    registry.add_test_method(test_none_alone_binds_a_parameter, test_none_alone_binds_a_parameter.__name__)
    registry.add_test_method(test_functions_where_a_callable_is_wanted, test_functions_where_a_callable_is_wanted.__name__)
    registry.add_test_method(test_tuples_next_to_other_containers, test_tuples_next_to_other_containers.__name__)
    registry.add_test_method(test_class_values_into_nullable_slots, test_class_values_into_nullable_slots.__name__)
    registry.add_test_method(test_isinstance_of_a_type_parameter, test_isinstance_of_a_type_parameter.__name__)
    registry.add_test_method(test_a_function_is_an_operand, test_a_function_is_an_operand.__name__)
    registry.add_test_method(test_branches_that_type_themselves, test_branches_that_type_themselves.__name__)
    registry.add_test_method(test_items_of_varargs, test_items_of_varargs.__name__)
    registry.add_test_method(test_items_of_next_and_yield, test_items_of_next_and_yield.__name__)
    registry.add_test_method(test_starred_targets_take_displays, test_starred_targets_take_displays.__name__)
    registry.add_test_method(test_optional_values, test_optional_values.__name__)
    registry.add_test_method(test_nones_branches_and_swaps, test_nones_branches_and_swaps.__name__)

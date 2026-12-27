# natpy-test: kind=case expect=run
# summary: Valid programs whose types come from a corner: empty containers next to each other, isinstance() of functions and of calls, values of a bounded type parameter
# exercises: 02-runtime-library/collections.md, 01-type-system/runtime-type-info.md
from __future__ import annotations

import builtins
import typing
from builtins import zip as pairs
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from enum import Enum, IntEnum

from test_registry import ITestRegistry


def no_items() -> set[int]:
    return set([])


def how_many(items: set[int]) -> int:
    return len(items)


def test_empty_containers() -> None:
    assert frozenset() == frozenset([]) and set([]) == set() and frozenset([]) == frozenset(())
    assert set() == set() and [] == [] and dict() == {} and [] + [] == [] and frozenset() | frozenset() == frozenset()
    assert len(frozenset([])) == 0 and how_many(set([])) == 0 and no_items() == set()
    a: set[int] = set([])
    a.add(1)
    b = set([])
    assert a == {1} and len(b) == 0 and set([]) != {1}


class Counter:
    n: int = 0

    def bump(self) -> None:
        self.n += 1

    def __call__(self) -> int:
        return self.n


def one() -> int:
    return 1


def is_function(f: Callable[[], int]) -> str:
    return f"{isinstance(f, Callable)} {isinstance(f, (int, Callable))} {isinstance(f, int)} {isinstance(f, object)}"


def of_maybe(x: Counter | None, d: D | None) -> str:
    return f"{isinstance(x, object)} {isinstance(d, (str, object))} {isinstance(d, A)}"


def test_isinstance_of_what_may_be_none() -> None:
    assert of_maybe(None, None) == "True True False" and of_maybe(Counter(), D()) == "True True True"


def test_isinstance_of_functions_and_calls() -> None:
    c = Counter()
    assert not isinstance(c.bump(), int) and c.n == 1
    if isinstance(c.bump(), (int, str)):
        c.n = 10
    assert c() == 2
    assert is_function(one) == "True True False True" and is_function(lambda: 2) == "True True False True"
    assert isinstance(one, Callable) and isinstance(lambda: 1, Callable) and not isinstance(None, Callable)
    assert isinstance(c, Callable) and not isinstance(1, Callable) and not isinstance("a", Callable)


class A:
    x: int = 1

    def me(self) -> str:
        return "A"


class D(A):
    y: int = 2

    def me(self) -> str:
        return "D"

    def d(self) -> str:
        return "d"


class E(D):
    pass


def shown(d: D) -> int:
    return d.y


def tested[T: A](x: T) -> str:
    if isinstance(x, D):
        d: D = x
        xs: list[D] = [x]
        return f"{x.y} {x.d()} {d.y} {shown(x)} {len(xs)} {x.me()}"
    return x.me()


def same[T: A](x: T, y: T) -> T:
    if not isinstance(x, D):
        return y
    x.y = 5
    y = x
    both: list[T] = [x, y]
    return both[1]


def maybe[T: A](x: T | None) -> str:
    if isinstance(x, D):
        return x.d()
    return "none" if x is None else x.me()


def narrowed[T: A](x: T) -> D | None:
    return x if isinstance(x, D) else None


def total[T: A](xs: list[T]) -> int:
    return sum(x.y for x in xs if isinstance(x, D)) + len([x for x in xs if isinstance(x, D) and x.y == 2])


class Holder[T: A]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def go(self) -> str:
        if isinstance(self.v, D):
            e: D = self.v
            return self.v.d() + e.d()
        return "-"


def test_isinstance_of_a_bounded_parameter() -> None:
    assert (tested(A()), tested(D()), tested(E())) == ("A", "2 d 2 2 1 D", "2 d 2 2 1 D")
    assert same(A(), D()).me() == "D" and same(D(), D()).me() == "D"
    assert (maybe(A()), maybe(D())) == ("A", "d")
    assert narrowed(A()) is None and narrowed(D()) is not None
    assert total([A(), D()]) == 3 and total([D(), D()]) == 6
    assert Holder(D()).go() == "dd" and Holder(A()).go() == "-"


class Letters:
    def __iter__(self) -> Iterator[str]:
        yield "a"
        yield "b"


def summed[T: Iterable[int]](x: T) -> int:
    n = 0
    for q in x:
        n += q
    return n + sum(q for q in x)


def joined[T: Letters](x: T) -> str:
    return "".join([q for q in x]) + "".join(q.upper() for q in x)


def entries[T: Mapping[str, int]](x: T) -> str:
    s = ""
    for k in x:
        s += k + str(x[k])
    return s


def items[T: Sequence[str]](x: T) -> str:
    return x[0] + str([q for q in x])


def test_loops_over_a_bounded_parameter() -> None:
    assert summed([1, 2]) == 6 and summed({5}) == 10
    assert joined(Letters()) == "abAB" and entries({"k": 1}) == "k1"
    assert items(["x", "y"]) == "x['x', 'y']"


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def __neg__(self) -> T:
        return self.v

    def __invert__(self) -> str:
        return "inv"


class IntBox(Box[int]):
    pass


def negated[Q: IntBox](q: Q) -> int:
    a: str = ~q
    b = -q
    return b + len(a) + -q


def opposite[Q: float](q: Q) -> Q:
    return -q


def test_unary_operators_of_a_bounded_parameter() -> None:
    assert negated(IntBox(5)) == 13 and opposite(2.5) == -2.5


class Color(Enum):
    RED = 1


def test_calls() -> None:
    assert Color(value=1) is Color.RED
    nested = list(list(list(list(list(list(list(list(list([1])))))))))
    assert nested == [1]


def applied(f: Callable[[int], int]) -> int:
    return f(5)


def test_lambdas_that_return_lambdas() -> None:
    add = lambda q: lambda r: q + r
    one_more = add(1)
    join = add("a")
    add(2)
    assert one_more(2) + one_more(3) == 7 and join("c").upper() == "AC"
    three = lambda q: lambda r: lambda s: q + r + s
    third = three(1)
    last = third(2)
    held: Callable[[int], int] = last
    assert last(3) == 6 and applied(last) == 8 and held(1) == 4


def many[T](*xs: T) -> list[T]:
    return [x for x in xs]


def shown_as_object(o: object) -> str:
    return str(o)


def test_calls_that_bind_nothing() -> None:
    n = 2
    many()
    assert f"{many()}" == "[]" and len(many()) == 0 and shown_as_object(many()) == "[]" and str([] * n) == "[]"
    assert len([] * 2) == 0 and [] + [] + [] == [] and [q for q in [] + []] == []


def either[T: A](x: T, d: T) -> T:
    return x if isinstance(x, D) else d


def collected[T: A](x: T, others: list[T]) -> list[T]:
    if isinstance(x, D):
        ys = [x] + others
        kept = {"k": x}
        kept["j"] = others[0]
        held = Box(x)
        others.append(held.v)
        x = others[0]
        return ys
    return [x]


def in_displays[T: A](x: T, y: T | None) -> int:
    if isinstance(x, D) and isinstance(y, D):
        ds: list[D] = [x, D()]
        by_name: dict[str, D] = {"x": x}
        pair: tuple[D, int] = (x, 1)
        what: object = x
        picked: D = x if len(ds) > 2 else y
        return len(ds) + len(by_name) + pair[1] + picked.y + (1 if what is not None else 0)
    return 0


def test_a_tested_value_in_displays() -> None:
    assert in_displays(D(), D()) == 7 and in_displays(D(), None) == 0


def test_a_tested_value_stays_of_its_parameter() -> None:
    assert either(D(), D()).me() == "D" and either(A(), D()).me() == "D"
    more: list[A] = [A()]
    assert len(collected(D(), [D()])) == 2 and len(collected(A(), more)) == 1


def concatenated[S: list[int]](a: S, b: S) -> S:
    return a + b


def repeated[S: list[int]](a: S) -> S:
    return a * 2


def popped[S: list[int]](a: S) -> int:
    return a.pop() + 1


def merged[S: set[int]](a: S, b: S) -> int:
    return len(a | b)


def members[B: Box[int]](a: B) -> int:
    v = a.v
    return v + a.v + 1 + -a


class Vector:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

    def __neg__(self) -> Vector:
        return Vector(-self.x)


def with_opposite[V: Vector](v: V) -> list[V]:
    pair = [v, -v]
    return pair


def test_bounds_with_type_arguments() -> None:
    assert concatenated([1], [2]) == [1, 2] and repeated([1]) == [1, 1] and popped([1, 2]) == 3
    assert merged({1}, {2}) == 2 and members(IntBox(4)) == 13
    assert with_opposite(Vector(3))[1].x == -3


class Suit(Enum):
    CLUBS = 1
    HEARTS = 2


class Item:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


def cast_through_the_module(o: object) -> int:
    return typing.cast(Item, o).n


def is_true[T](x: T) -> bool:
    return x is True


def until[T: int](n: T) -> Iterator[int]:
    if n > 1:
        return
    yield n


def test_functions_by_other_names() -> None:
    assert list(pairs([1], ["a"], [2.5])) == [(1, "a", 2.5)] and list(pairs([1])) == [(1,)]
    assert list(builtins.zip([1], [2], [3], [4])) == [(1, 2, 3, 4)] and list(builtins.zip([1], [2])) == [(1, 2)]
    assert cast_through_the_module(Item(4)) == 4 and typing.cast(int, 3) + 1 == 4


def test_values_of_no_order_or_type() -> None:
    seen: list[int] = []

    def note(n: int):
        if n > 1:
            return
        seen.append(n)

    note(1)
    note(2)
    assert seen == [1]
    assert [c.name for c in sorted(Suit, key=lambda c: -c.value)] == ["HEARTS", "CLUBS"]
    assert max(Suit.CLUBS, Suit.HEARTS, key=lambda c: c.value) is Suit.HEARTS
    assert not is_true(Suit.CLUBS) and is_true(True) and not is_true(1) and not is_true("a")
    xs = [1, 2]
    assert next((None for x in xs), 3) is None and next((None for x in xs if x > 5), 3) == 3
    assert next((None for x in xs), None) is None and str(next((None for x in xs if x > 5), "none")) == "none"
    assert list(until(1)) == [1] and list(until(2)) == []


def in_loops(n: int, xs: list[int]) -> list[object]:
    """What nothing types holds objects."""
    out: list[object] = []
    for i in xs:
        if i in [y for y in []] or i in {y: y for y in []} or i in {y for y in []} or i in ([] if n else []):
            out.append(i)
    while n in [y for y in []]:
        n -= 1
    for x in (y for y in []):
        out.append(x)
    for x2 in [] if n else []:
        out.append(x2)
    for x3 in [y for y in []]:
        out.append(x3)
    for a, b in []:
        out.append(a)
    for a2, (b2, *c2) in []:
        out.append(c2)
    for x4 in [[y for y in []]]:
        out.append(len(x4))
    for x5 in [{}]:
        out.append(len(x5))
    for x6, y6 in [([], 1)]:
        out.append(y6)
    for x7 in [][:1]:
        out.append(x7)
    [y for y in []].append(1)
    return out


def test_items_of_no_type() -> None:
    assert in_loops(1, [1, 2]) == [0, 0, 1]
    assert [z for z in ([] if len("a") else [])] == [] and [z for z in [[]]] == [[]] and sorted([y for y in []]) == []
    assert [len(z) for z in ([] for _ in range(2))] == [0, 0]


def first_item[T](xs: tuple[T, ...]) -> T:
    return xs[0]


def second_item[T, U](p: tuple[T, U, U]) -> U:
    return p[1]


def test_none_beside_a_spread() -> None:
    a = (1, 2)
    assert first_item((None, *a)) is None and second_item((None, *a)) == 1 and first_item(([], *([1], [2]))) == []
    t: tuple[int | None, ...] = (None, *a)
    s: tuple[str | None, ...] = (None, *("x", "y"), "z")
    whole: tuple[int | None, int, str] | None = (None, *(1, "b")) if len(a) == 2 else None
    lists: tuple[list[int], ...] = ([], *([1], [2]))
    assert t == (None, 1, 2) and s == (None, "x", "y", "z") and whole == (None, 1, "b") and len(lists) == 3
    assert [str(i) for i in (None, *(1, "b"))] == ["None", "1", "b"]


class Held:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


def held_or_not(maybe: Held | None, sure: Held) -> list[int]:
    first = lambda o: 0 if o is None else o.v
    then_none = lambda o: 0 if o is None else o.v
    return [first(sure), first(None), first(maybe), then_none(maybe), then_none(None)]


def test_none_given_to_a_lambda() -> None:
    assert held_or_not(Held(1), Held(2)) == [2, 0, 1, 1, 0] and held_or_not(None, Held(2)) == [2, 0, 0, 0, 0]
    a_held = Held(5)
    b_held: Held | None = Held(6)
    either = lambda o, d: o.v if o is not None else d
    assert [either(b_held, 1), either(None, 1), either(a_held, 2)] == [6, 1, 5]
    first = lambda o: 0 if o is None else o.v
    assert [first(None), first(a_held), first(None), first(b_held)] == [0, 5, 0, 6]
    number = lambda k: -1 if k is None else k + 1
    assert [number(None), number(3), number(None)] == [-1, 4, -1]
    size = lambda x: 0 if x is None else x.count(1)
    assert [size(None), size([1, 1])] == [0, 2]
    held = lambda s: [s]
    assert [str(held("a")), str(held(None))] == ["['a']", "[None]"]
    shown = lambda s: str(s)
    assert [shown(None), shown(1), shown("x"), shown(None)] == ["None", "1", "x", "None"]
    len = lambda n: n * 2
    assert len(4) == 8
    nothing = lambda x: x is None
    assert nothing(None) and (lambda x=None: x is None)() and (lambda y: y is None)(None)


def one_more(x: int) -> int:
    return x + 1


def held_of(x: int) -> Held:
    return Held(x)


def nothing_of(x: int) -> None:
    log_of_nothing.append(x)


log_of_nothing: list[int] = []


def picked(k: int, c: Callable[[int], int] | None) -> Callable[[int], object] | None:
    return c if k == 0 else one_more if k == 1 else None


def picked_or_builtin(k: int) -> Callable[[int], object] | None:
    return None if k == 0 else one_more if k == 1 else abs


def picked_nullable_result(k: int) -> Callable[[int], object | None] | None:
    return None if k == 0 else held_of if k == 1 else nothing_of if k == 2 else (lambda n: None)


def counted(n: int) -> Iterator[int]:
    for i in range(n):
        yield i


def test_cast_generators_and_empty_displays_read() -> None:
    held = typing.cast(object, counted(3))
    assert held is not None
    assert next(None for _ in [1]) is None and next((None for _ in [1]), None) is None and len([][:1]) == 0
    try:
        [][0]
    except IndexError:
        return
    assert False


def test_none_beside_a_converted_function() -> None:
    out: list[str] = []
    for k in range(4):
        for c in (None, one_more):
            f = picked(k, c)
            out.append("-" if f is None else str(f(3)))
        b = picked_or_builtin(k)
        out.append("-" if b is None else str(b(-3)))
        r = picked_nullable_result(k)
        out.append("-" if r is None else str(r(5) is None))
    assert out == ["-", "4", "-", "-", "4", "4", "-2", "False", "-", "-", "3", "True", "-", "-", "3", "True"]
    assert log_of_nothing == [5]


class Beast:
    def name(self) -> str:
        return "beast"


class Cat(Beast):
    pass


def beasts(xs: tuple[Iterable[Beast], ...]) -> list[str]:
    return [a.name() for x in xs for a in x]


class Total:
    n: int

    def __init__(self) -> None:
        self.n = 1

    def __iadd__(self, o: int | None) -> Total:
        self.n += o if o is not None else 100
        return self


def test_views_inside_tuples_and_none_added() -> None:
    cats = [Cat()]
    pair = (cats, cats)
    two: tuple[Sequence[Beast], Iterable[Beast]] = pair
    assert beasts((cats, cats)) == beasts(pair) == ["beast", "beast"] and two[0][0].name() == "beast"
    total = Total()
    total += None
    total += 2
    assert total.n == 103


def visited(x: Iterable[object]) -> int:
    return len([v for v in x])


def test_dict_displays_seen_as_iterables() -> None:
    d = {4: 5}
    whole: Iterable[object] = {1: "a"}
    empty: Iterable[int] = {}
    assert [visited({1: 2}), visited(d), visited({k: 1 for k in (7, 8)}), visited(whole), visited({})] == [1, 1, 2, 1, 0]
    assert len(list(empty)) == 0


def seen_as_beasts(cats: list[Cat], maybe: list[Cat] | None) -> list[int]:
    items: list[Sequence[Beast]] = [cats or list(cats), cats if len(cats) > 1 else [Cat()]]
    named: dict[str, Sequence[Beast]] = {"a": cats or [Cat()]}
    pair: tuple[Sequence[Beast], int] = (cats or list(cats), 1)
    nullable: list[Sequence[Beast] | None] = [maybe or None, maybe]
    return [len(i) for i in items] + [len(named["a"]), len(pair[0]), len([n for n in nullable if n is not None])]


def test_views_of_the_operands_of_or() -> None:
    assert seen_as_beasts([], None) == [0, 1, 1, 0, 0] and seen_as_beasts([Cat(), Cat()], [Cat()]) == [2, 2, 2, 2, 2]


def object_text(o: object) -> str:
    return str(o)


def none_beside[T](x: T) -> list[str]:
    held: object = (None, x)
    return [object_text((None, x)), object_text(held), object_text((None, (None, x))), object_text([(None, x)]), str((None, x))]


def quotient[T: (int, float)](x: T, y: T) -> str:
    q, r = divmod(x, y)
    return f"{q} {r} {divmod(x, y)} {-x} {+x} {sum([x, y])}"


class Spot(IntEnum):
    FIRST = 0
    SECOND = 1


def item_at[I: IntEnum](xs: list[str], i: I) -> str:
    return xs[i]


def flipped[I: (int, bool)](xs: list[str], i: I) -> str:
    return f"{xs[i]}"


def test_operators_of_type_parameters() -> None:
    assert none_beside(1) == ["(None, 1)", "(None, 1)", "(None, (None, 1))", "[(None, 1)]", "(None, 1)"]
    assert none_beside("a")[2] == "(None, (None, 'a'))"
    assert quotient(7, 2) == "3 1 (3, 1) -7 7 9" and quotient(7.5, 2.0) == "3.0 1.5 (3.0, 1.5) -7.5 7.5 9.5"
    assert item_at(["a", "b"], Spot.SECOND) == "b" and flipped(["a", "b"], 1) == "b"


def test_displays_of_no_type_joined() -> None:
    some = len("a") == 1
    assert ([] or [[]]) == [[]] and [[]] == [[]] and [{}] == [{}] and [[]] != [[], []] and not [[]] < [[]]
    assert str(([] if some else [[]]) or []) == "[]" and str([[]] + [[]]) == "[[], []]" and str({} or {1: []}) == "{1: []}"
    assert str(([], [[]])) == "([], [[]])" and [len(q) for q in [] or [[], []]] == [0, 0] and len([[]] or []) == 1


def test_lambdas_and_next_of_none() -> None:
    more = lambda x: x + 1
    assert more(1) == 2 and not isinstance(more, int) and isinstance(more, (int, Callable)) and isinstance(more, object)
    assert (lambda a=-1: a)() == -1 and (lambda a=(): len(a))() == 0
    ones = [1]
    assert max(ones, []) == [1] and min([], ones) == [] and max(set(ones), set()) == {1} and max([], []) == []
    empty: list[int] = []
    assert next((None for _ in [1]), 3) is None and next((None for _ in empty), 3) == 3


class Split:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __divmod__(self, o: Split) -> Split:
        return Split(self.n // o.n)

    def __rdivmod__(self, o: int) -> int:
        return o // self.n

    def __sub__(self, o: Split) -> Split:
        return Split(self.n - o.n)

    def __rsub__(self, o: int) -> str:
        return f"{o - self.n}"


class Second(typing.SupportsIndex):
    def __index__(self) -> int:
        return 1


def halves[S: Split](x: S, y: S) -> tuple[int, int, str]:
    return divmod(x, y).n, divmod(9, y), 9 - y


class AnyLeft:
    def __rdivmod__(self, o: object) -> str:
        return f"of {o}"


def reflected[A, B: AnyLeft](a: A, b: B) -> str:
    return divmod(a, b)


def indexed[X: typing.SupportsIndex](xs: list[str], x: X) -> str:
    return xs[x]


def spots[I: IntEnum](x: I, y: I) -> str:
    q, r = divmod(x, y)
    return f"{q} {r} {-x} {~x} {sum([x, y])}"


def spots_seen_as_ints(a: list[Spot], b: list[Spot]) -> int:
    both: list[Iterable[int]] = [a or b]
    return len(both)


def test_dunders_of_a_bound() -> None:
    assert reflected("a", AnyLeft()) == "of a"
    assert halves(Split(7), Split(2)) == (3, 4, "7") and indexed(["a", "b"], Second()) == "b"
    assert spots(Spot.SECOND, Spot.SECOND) == "1 0 -1 -2 2" and spots_seen_as_ints([], [Spot.FIRST]) == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_empty_containers, test_empty_containers.__name__)
    registry.add_test_method(test_isinstance_of_functions_and_calls, test_isinstance_of_functions_and_calls.__name__)
    registry.add_test_method(test_isinstance_of_a_bounded_parameter, test_isinstance_of_a_bounded_parameter.__name__)
    registry.add_test_method(test_loops_over_a_bounded_parameter, test_loops_over_a_bounded_parameter.__name__)
    registry.add_test_method(test_unary_operators_of_a_bounded_parameter, test_unary_operators_of_a_bounded_parameter.__name__)
    registry.add_test_method(test_calls, test_calls.__name__)
    registry.add_test_method(test_lambdas_that_return_lambdas, test_lambdas_that_return_lambdas.__name__)
    registry.add_test_method(test_calls_that_bind_nothing, test_calls_that_bind_nothing.__name__)
    registry.add_test_method(test_a_tested_value_stays_of_its_parameter, test_a_tested_value_stays_of_its_parameter.__name__)
    registry.add_test_method(test_bounds_with_type_arguments, test_bounds_with_type_arguments.__name__)
    registry.add_test_method(test_isinstance_of_what_may_be_none, test_isinstance_of_what_may_be_none.__name__)
    registry.add_test_method(test_a_tested_value_in_displays, test_a_tested_value_in_displays.__name__)
    registry.add_test_method(test_functions_by_other_names, test_functions_by_other_names.__name__)
    registry.add_test_method(test_values_of_no_order_or_type, test_values_of_no_order_or_type.__name__)
    registry.add_test_method(test_items_of_no_type, test_items_of_no_type.__name__)
    registry.add_test_method(test_none_beside_a_spread, test_none_beside_a_spread.__name__)
    registry.add_test_method(test_none_given_to_a_lambda, test_none_given_to_a_lambda.__name__)
    registry.add_test_method(test_none_beside_a_converted_function, test_none_beside_a_converted_function.__name__)
    registry.add_test_method(test_views_inside_tuples_and_none_added, test_views_inside_tuples_and_none_added.__name__)
    registry.add_test_method(test_cast_generators_and_empty_displays_read, test_cast_generators_and_empty_displays_read.__name__)
    registry.add_test_method(test_dict_displays_seen_as_iterables, test_dict_displays_seen_as_iterables.__name__)
    registry.add_test_method(test_views_of_the_operands_of_or, test_views_of_the_operands_of_or.__name__)
    registry.add_test_method(test_operators_of_type_parameters, test_operators_of_type_parameters.__name__)
    registry.add_test_method(test_displays_of_no_type_joined, test_displays_of_no_type_joined.__name__)
    registry.add_test_method(test_lambdas_and_next_of_none, test_lambdas_and_next_of_none.__name__)
    registry.add_test_method(test_dunders_of_a_bound, test_dunders_of_a_bound.__name__)

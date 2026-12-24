# natpy-test: kind=case expect=run
# summary: a typed slot decides what a generic call's arguments leave open; conversions into nullable and object slots
from __future__ import annotations

import itertools
from collections.abc import Callable, Iterable, MutableMapping, MutableSequence, MutableSet, Sequence

from test_registry import ITestRegistry


class Animal:
    def name(self) -> str:
        return "animal"


class Cat(Animal):
    def name(self) -> str:
        return "cat"


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


class Source[T]:
    def peek(self, fallback: T) -> T | None:
        return None

    def make(self) -> Animal:
        return Animal()


class Numbers(Source[int]):
    def peek(self, fallback: int) -> int:
        return fallback + 1

    def make(self) -> Cat:
        return Cat()


class Cats(Source[Animal]):
    def peek(self, fallback: Animal) -> Cat:
        return Cat()


def same[T](xs: list[T]) -> list[T]:
    return xs


def named[T: Animal](xs: list[T]) -> list[T]:
    return xs


def labels() -> list[str]:
    return ["a", "b"]


def cat() -> Cat:
    return Cat()


def show(x: object | None) -> str:
    return "none" if x is None else str(x)


def peek_name(s: Source[Animal]) -> str:
    got = s.peek(Animal())
    return "none" if got is None else got.name()


def total(xs: Sequence[object]) -> int:
    return len(xs)


def returned() -> dict[str, list[object]]:
    return {"k": list(labels())}


def test_constructors_and_calls() -> None:
    a: list[int] = same([])
    a.append(1)
    b: list[int] = sorted([])
    c: list[float] = sorted([2, 1])
    d: Box[Animal] = Box(Cat())
    e: list[object] = list(labels())
    e.append(3)
    f: set[object] = set(labels())
    f.add(3)
    g: frozenset[float] = frozenset([1, 2])
    pets = named([])
    pets.append(cat())
    assert a == [1] and b == [] and c == [1.0, 2.0] and d.v.name() == "cat"
    assert e == ["a", "b", 3] and len(f) == 3 and 2.0 in g
    assert [p.name() for p in pets] == ["cat"]
    assert returned()["k"] == ["a", "b"]
    assert len(dict([])) == 0


def test_displays() -> None:
    a = [list(), [1]]
    b = [[]] + [[1]]
    c = (1, None)
    d: dict[tuple[object, int], int] = {("a", 1): 5}
    assert a == [[], [1]] and b == [[], [1]] and str(c) == "(1, None)" and d[("a", 1)] == 5


def check_nullable_slots(flag: bool) -> None:
    xs: list[Animal | None] = [cat()]
    xs.append(cat())
    xs.append(None)
    f: Callable[[], Animal | None] = lambda: cat()
    held: Animal | None = None
    held = cat()
    made = f()
    first = xs[0]
    assert len(xs) == 3 and first is not None and first.name() == "cat"
    assert made is not None and made.name() == "cat" and held.name() == "cat"
    assert show(cat().name()) == "cat" and show(None) == "none"
    assert total(labels() if flag else ["c"]) == (2 if flag else 1)


def callables(flag: bool, p: Callable[[], Cat]) -> Callable[[], object]:
    return p if flag else cat


def test_narrowing_overrides() -> None:
    n: Source[int] = Numbers()
    assert n.peek(1) == 2 and Numbers().peek(1) + 1 == 3 and n.make().name() == "cat"
    assert peek_name(Cats()) == "cat" and peek_name(Source[Animal]()) == "none"
    assert isinstance(callables(True, cat)(), Cat)


def test_conditional_slots() -> None:
    check_nullable_slots(True)
    check_nullable_slots(False)


def joined(xs: Iterable[object]) -> str:
    return " ".join([str(x) for x in xs])


def test_slot_keeps_what_the_call_computes() -> None:
    assert joined(sorted(["b", "c", "a"])) == "a b c"
    xs: Sequence[object] = sorted([3, 1, 2])
    assert joined(xs) == "1 2 3"
    maybe: Sequence[object] | None = sorted(["b", "a"])
    assert maybe is not None and joined(maybe) == "a b"
    copied: list[object] = list(sorted(["b", "a"]))
    copied.append(3)
    assert joined(copied) == "a b 3"


def test_containers_from_iterables() -> None:
    names = ["b", "a"]
    mapped: list[object] = list(map(lambda s: s + "x", names))
    chained: list[object] = list(itertools.chain(names, names))
    backwards: list[object] = list(reversed(names))
    generated: list[object] = list(s for s in names)
    explicit = list[object](names)
    explicit.append(1)
    assert joined(mapped) == "bx ax" and joined(chained) == "b a b a" and joined(backwards) == "a b"
    assert joined(generated) == "b a" and joined(explicit) == "b a 1"
    assert joined(map(lambda s: s + "y", names)) == "by ay"
    animals: list[Animal] = list(c for c in [Cat()])
    animals.append(Animal())
    assert [a.name() for a in animals] == ["cat", "animal"]
    grouped: dict[str, list[int]] = {k: list() for k in names}
    grouped["a"].append(1)
    assert grouped["a"] == [1] and grouped["b"] == []


def test_constructors_into_abstract_slots() -> None:
    m: MutableMapping[str, object] = dict([("a", 1)])
    m["b"] = "x"
    s: MutableSequence[object] = list(["a"])
    s.append(1)
    u: MutableSet[int] = set()
    u.add(1)
    assert len(m) == 2 and joined(s) == "a 1" and len(u) == 1
    k = 10
    f: Box[Callable[[int], object]] = Box(lambda i: i + k)
    assert str(f.v(3)) == "13"


class User:
    age: int
    name: str = "u"

    def __init__(self, age: int = 30) -> None:
        self.age = age


def by_field[T, V](get: Callable[[T], V], want: V) -> Callable[[T], bool]:
    return lambda x: get(x) == want


def through[T, V](get: Callable[[T], V]) -> Callable[[T], V]:
    return lambda x: get(x)


def compose[A, B, C](f: Callable[[A], B], g: Callable[[B], C]) -> Callable[[A], C]:
    return lambda x: g(f(x))


def negate[T](p: Callable[[T], bool]) -> Callable[[T], bool]:
    return lambda x: not p(x)


def with_value[T, V](v: V, f: Callable[[T], V]) -> tuple[Callable[[T], V], V]:
    return (f, v)


class Table:
    key: Callable[[User], int]

    def __init__(self) -> None:
        self.key = through(lambda u: u.age)

    def pick(self, p: Callable[[User], bool], us: list[User]) -> int:
        return len([u for u in us if p(u)])


def name_getter() -> Callable[[User], str]:
    return through(lambda u: u.name)


# A type parameter that only lambda parameters mention comes from the slot the call flows into.
def test_slot_types_a_lambda_parameter() -> None:
    p: Callable[[User], bool] = by_field(lambda u: u.age, 30)
    assert p(User()) and not p(User(1))
    c: Callable[[User], str] = compose(lambda u: u.age, lambda n: str(n + 1))
    n: Callable[[int], bool] = negate(lambda v: v > 3)
    size: Callable[[str], int] = through(len)
    assert c(User(4)) == "5" and not n(4) and n(2) and size("abc") == 3
    assert name_getter()(User()) == "u" and Table().key(User(7)) == 7
    assert Table().pick(by_field(want=3, get=lambda u: u.age), [User(), User(3)]) == 1
    assert Table().pick(negate(by_field(lambda u: u.age, 3)), [User(), User(3), User(4)]) == 2
    ps: list[Callable[[User], bool]] = [by_field(lambda u: u.name, "u"), negate(lambda u: u.age > 3)]
    assert [q(User()) for q in ps] == [True, False]
    t: tuple[Callable[[User], int], int] = with_value(3, lambda u: u.age)
    late: Callable[[User], bool] | None = None
    late = negate(p) if t[1] > 5 else negate(lambda u: u.age == 1)
    assert t[0](User(8)) == 8 and not late(User(1))
    assert len(list(filter(by_field(lambda u: u.age, 30), [User(), User(3)]))) == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_constructors_and_calls, test_constructors_and_calls.__name__)
    registry.add_test_method(test_displays, test_displays.__name__)
    registry.add_test_method(test_conditional_slots, test_conditional_slots.__name__)
    registry.add_test_method(test_narrowing_overrides, test_narrowing_overrides.__name__)
    registry.add_test_method(test_slot_keeps_what_the_call_computes, test_slot_keeps_what_the_call_computes.__name__)
    registry.add_test_method(test_containers_from_iterables, test_containers_from_iterables.__name__)
    registry.add_test_method(test_constructors_into_abstract_slots, test_constructors_into_abstract_slots.__name__)
    registry.add_test_method(test_slot_types_a_lambda_parameter, test_slot_types_a_lambda_parameter.__name__)

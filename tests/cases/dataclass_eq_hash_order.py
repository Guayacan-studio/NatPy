# natpy-test: kind=case expect=run
# summary: @dataclass-synthesized __eq__/__hash__/ordering on reference (and
#   @value_type) dataclasses, CPython's full eq/frozen/unsafe_hash matrix --
#   equal-but-distinct instances as dict keys/set members, `in` on lists, `!=`,
#   hash(), the unhashable non-frozen eq=True case, field(compare=/hash=),
#   order=True tuple ordering, and eq across dataclass inheritance
# exercises: 01-type-system/classes-inheritance.md §5a,
#   03-semantics/operators-dunders.md §7

from __future__ import annotations
from test_registry import ITestRegistry
from dataclasses import dataclass, field
from typing import final
from natpy import value_type


@final
@dataclass(frozen=True)
class Key:
    language: str
    value: str


@dataclass
class Mutable:
    x: int
    tags: list[str]


@dataclass(eq=False)
class ByIdentity:
    x: int


@dataclass(unsafe_hash=True)
class UnsafeHash:
    x: int
    y: str


@dataclass(frozen=True)
class OwnHash:
    x: int

    def __hash__(self) -> int:
        return 7


@dataclass(frozen=True)
class OwnEq:
    x: int
    y: int

    def __eq__(self, other: object) -> bool:
        if isinstance(other, OwnEq):
            return self.x == other.x
        return False


@dataclass(frozen=True)
class Partial:
    x: int
    note: str = field(default="", compare=False)
    weight: int = field(default=0, hash=False)


@dataclass(order=True, frozen=True)
class Version:
    major: int
    minor: int
    label: str = ""


@dataclass(order=True)
class Scored:
    score: float
    name: str = field(compare=False, default="")


@dataclass(frozen=True)
class Base:
    a: int


@dataclass(frozen=True)
class Derived(Base):
    b: int


class Plain(Base):
    pass


@dataclass(frozen=True)
class Nested:
    key: Key
    maybe: Key | None
    pair: tuple[int, str]


@dataclass(frozen=True)
class Box[T]:
    item: T


@dataclass(frozen=True, order=True)
@value_type
class Cell:
    row: int
    col: int
    note: str = field(default="", compare=False)


def test_frozen_eq_hash() -> None:
    lang: str = "e" + "s"
    a = Key("es", "hola")
    b = Key(lang, "hola")
    assert a == b
    assert not (a != b)
    assert a is not b
    assert hash(a) == hash(b)
    assert a != Key("es", "adios")
    table: dict[Key, str] = dict[Key, str]()
    table[a] = "hello"
    assert table.get(b, "miss") == "hello"
    assert b in table
    assert Key("en", "hola") not in table
    seen: set[Key] = {a}
    assert b in seen
    seen.add(b)
    assert len(seen) == 1
    keys: list[Key] = [Key("en", "x"), a]
    assert b in keys
    assert keys.index(b) == 1
    assert keys.count(Key("en", "x")) == 1


def test_non_frozen_eq_is_unhashable() -> None:
    m = Mutable(1, ["a"])
    n = Mutable(1, ["a"])
    assert m == n
    n.tags.append("b")
    assert m != n
    raised = False
    try:
        hash(m)
    except TypeError:
        raised = True
    assert raised
    assert m in [Mutable(0, []), n, Mutable(1, ["a"])]


def test_eq_false_is_identity() -> None:
    p = ByIdentity(1)
    q = ByIdentity(1)
    assert p != q
    assert p == p
    d: dict[ByIdentity, str] = {p: "p"}
    assert d.get(q, "miss") == "miss"
    assert d[p] == "p"


def test_unsafe_hash() -> None:
    u = UnsafeHash(1, "a")
    v = UnsafeHash(1, "a")
    assert hash(u) == hash(v)
    d: dict[UnsafeHash, int] = {u: 5}
    assert d[v] == 5
    v.x = 2
    assert u != v


def test_explicit_dunders_win() -> None:
    assert hash(OwnHash(1)) == 7
    assert hash(OwnHash(2)) == 7
    assert OwnHash(1) == OwnHash(1)
    assert OwnHash(1) != OwnHash(2)
    assert OwnEq(1, 2) == OwnEq(1, 3)
    assert hash(OwnEq(1, 2)) == hash(OwnEq(1, 2))


def test_field_compare_and_hash() -> None:
    assert Partial(1, "a") == Partial(1, "b")
    assert hash(Partial(1, "a")) == hash(Partial(1, "b"))
    assert Partial(1, "a", 1) != Partial(1, "a", 2)
    assert hash(Partial(1, "a", 1)) == hash(Partial(1, "a", 2))
    d: dict[Partial, str] = {Partial(3, "x", 4): "found"}
    assert d.get(Partial(3, "y", 4), "miss") == "found"
    assert d.get(Partial(3, "y", 5), "miss") == "miss"


def test_order() -> None:
    assert Version(1, 2) < Version(1, 3)
    assert Version(1, 2) <= Version(1, 2)
    assert not (Version(1, 2) < Version(1, 2))
    assert Version(2, 0) > Version(1, 9)
    assert Version(2, 0) >= Version(2, 0, "")
    assert Version(1, 2, "a") < Version(1, 2, "b")
    versions: list[Version] = [Version(2, 0), Version(1, 5, "rc"), Version(1, 5), Version(0, 9)]
    ordered = sorted(versions)
    assert ordered[0] == Version(0, 9)
    assert ordered[1] == Version(1, 5)
    assert ordered[2] == Version(1, 5, "rc")
    assert ordered[3] == Version(2, 0)
    assert max(versions) == Version(2, 0)
    assert min(versions) == Version(0, 9)
    assert Scored(1.5, "a") < Scored(2.0, "b")
    assert Scored(1.5, "a") == Scored(1.5, "z")
    assert Scored(1.5, "a") <= Scored(1.5, "z")
    assert not (Scored(1.5, "z") < Scored(1.5, "a"))
    assert Cell(1, 2) < Cell(1, 3)
    assert Cell(1, 2, "x") == Cell(1, 2, "y")
    assert sorted([Cell(2, 0), Cell(1, 9)])[0] == Cell(1, 9)


def test_inheritance() -> None:
    assert Derived(1, 2) == Derived(1, 2)
    assert Derived(1, 2) != Derived(1, 3)
    assert Derived(1, 2) != Derived(2, 2)
    assert hash(Derived(1, 2)) == hash(Derived(1, 2))
    base: Base = Derived(1, 2)
    assert base != Base(1)
    assert Base(1) != base
    assert base == Derived(1, 2)
    # A plain subclass inherits Base's __eq__/__hash__, which require the exact same class.
    assert Plain(1) == Plain(1)
    assert Plain(1) != Base(1)
    assert hash(Plain(1)) == hash(Plain(1))
    d: dict[Base, str] = {Derived(1, 2): "derived", Base(1): "base"}
    assert d[Derived(1, 2)] == "derived"
    assert d[Base(1)] == "base"
    assert len(d) == 2


def test_nested_and_generic() -> None:
    n1 = Nested(Key("a", "b"), None, (1, "x"))
    n2 = Nested(Key("a", "b"), None, (1, "x"))
    assert n1 == n2
    assert hash(n1) == hash(n2)
    assert n1 != Nested(Key("a", "b"), Key("c", "d"), (1, "x"))
    assert n1 != Nested(Key("a", "b"), None, (2, "x"))
    assert Nested(Key("a", "b"), Key("c", "d"), (1, "x")) == Nested(Key("a", "b"), Key("c", "d"), (1, "x"))
    assert Box[int](3) == Box[int](3)
    assert Box[str]("a") != Box[str]("b")
    boxes: set[Box[int]] = {Box[int](1), Box[int](1), Box[int](2)}
    assert len(boxes) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_frozen_eq_hash, test_frozen_eq_hash.__name__)
    registry.add_test_method(test_non_frozen_eq_is_unhashable, test_non_frozen_eq_is_unhashable.__name__)
    registry.add_test_method(test_eq_false_is_identity, test_eq_false_is_identity.__name__)
    registry.add_test_method(test_unsafe_hash, test_unsafe_hash.__name__)
    registry.add_test_method(test_explicit_dunders_win, test_explicit_dunders_win.__name__)
    registry.add_test_method(test_field_compare_and_hash, test_field_compare_and_hash.__name__)
    registry.add_test_method(test_order, test_order.__name__)
    registry.add_test_method(test_inheritance, test_inheritance.__name__)
    registry.add_test_method(test_nested_and_generic, test_nested_and_generic.__name__)

# natpy-test: kind=case expect=run
# summary: @value_type dataclass layout, equality, ordering, and value/reference divergence
# exercises: value-vs-reference.md, classes-inheritance.md, collections.md, memory-model.md, operators-dunders.md, strings.md, classes-inheritance.md's type[C] section

from __future__ import annotations
from test_registry import ITestRegistry
from dataclasses import dataclass
from typing import cast
from natpy import value_type


# ---- value_type_dataclass ----

@dataclass(frozen=True)
@value_type
class Point2D:
    x: float
    y: float


@dataclass(frozen=True)
@value_type
class Point3D(Point2D):
    z: float


p: Point3D = Point3D(1.0, 2.0, 3.0)


def test_value_type_dataclass() -> None:
    assert p.x == 1.0
    assert p.y == 2.0
    assert p.z == 3.0


# ---- value_type_collection_inference ----

@dataclass(frozen=True)
@value_type
class Point:
    x: float
    y: float


@dataclass
class Tag:
    name: str


def total_x(points: list[Point]) -> float:
    acc: float = 0.0
    for p in points:
        acc = acc + p.x
    return acc


def test_value_type_collection_inference() -> None:
    ys = [Point(1.0, 2.0), Point(3.0, 4.0)]
    assert ys[0].x == 1.0
    assert ys[0].y == 2.0
    assert ys[1].x == 3.0
    assert len(ys) == 2
    assert total_x(ys) == 4.0
    tags = [Tag('a'), Tag('b')]
    assert tags[1].name == 'b'
    nested = [[1, 2], [3]]
    assert nested[0][1] == 2
    assert len(nested[1]) == 1
    by_name = {'origin': Point(0.0, 0.0), 'unit': Point(1.0, 1.0)}
    assert by_name['unit'].x == 1.0
    assert by_name['origin'].y == 0.0
    seen = {'a', 'b', 'a'}
    assert len(seen) == 2
    d: dict[str, Point] = {}
    d['a'] = Point(7.0, 8.0)
    d['b'] = Point(9.0, 10.0)
    sum_x: float = 0.0
    for v in d.values():
        sum_x = sum_x + v.x
    assert sum_x == 16.0
    key_len: int = 0
    for k in d.keys():
        key_len = key_len + len(k)
    assert key_len == 2
    objs: list[object] = [1, Point(11.0, 12.0), 'hi']
    assert len(objs) == 3
    assert cast(int, objs[0]) == 1
    boxed: Point = cast(Point, objs[1])
    assert boxed.x == 11.0
    assert boxed.y == 12.0
    assert cast(str, objs[2]) == 'hi'
    omap: dict[str, object] = {'n': 3, 'p': Point(13.0, 14.0)}
    assert cast(int, omap['n']) == 3
    assert cast(Point, omap['p']).y == 14.0


# ---- dataclass_equality ----

@dataclass(frozen=True)
@value_type
class Vector2D:
    x: float
    y: float
    label: str


@dataclass(frozen=True, eq=False)
@value_type
class LegacyToken:
    id: int


v1: Vector2D = Vector2D(1.0, 2.0, 'A')


v2: Vector2D = Vector2D(1.0, 2.0, 'A')


def test_dataclass_equality() -> None:
    assert v1 == v2
    t: LegacyToken = LegacyToken(1)
    assert t.id == 1


# ---- dataclass_optional_reference_field_equality ----
# Regression: the auto-generated __eq__ for a dataclass with a
# `SomeInterface | None` field needs NullableRef<T> == NullableRef<T>, which
# object.h previously didn't overload (only the NullableRef/Ref mixes).

class Labeler:
    def label(self) -> str:
        return 'labeler'


@dataclass(frozen=True)
@value_type
class Holder:
    x: int
    p: Labeler | None


def test_dataclass_optional_reference_field_equality() -> None:
    shared: Labeler = Labeler()
    assert Holder(1, None) == Holder(1, None)
    assert Holder(1, shared) == Holder(1, shared)
    assert Holder(1, shared) != Holder(1, None)
    assert Holder(1, None) != Holder(1, Labeler())


# ---- dataclass_ordering ----

@dataclass(frozen=True, order=True)
@value_type
class Score:
    points: int
    bonus: int


low: Score = Score(1, 0)


high: Score = Score(2, 0)


same_as_low: Score = Score(1, 0)


def test_dataclass_ordering() -> None:
    assert low < high
    assert not high < low
    assert low <= same_as_low
    assert high > low
    assert low >= same_as_low
    assert not low > high


# ---- mixed_value_type_str ----

@dataclass(frozen=True)
@value_type
class UserToken:
    id: int
    secret_key: str
    weight: float


t: UserToken = UserToken(1, 'abc', 2.5)


def test_mixed_value_type_str() -> None:
    assert t.id == 1
    assert t.secret_key == 'abc'
    assert t.weight == 2.5


# ---- type_value_static_property_divergence ----

class Base:

    @property
    def label(self) -> str:
        return 'base'


class Derived(Base):

    @property
    def label(self) -> str:
        return 'derived'


def test_type_value_static_property_divergence() -> None:
    d = Derived()
    assert d.label == 'derived'
    base_typ: type[Base] = Derived
    assert base_typ == Derived
    assert base_typ.label.fget(d) == 'derived'
    assert Derived.label.fget(d) == 'derived'
    assert type(d).label.fget(d) == 'derived'


# ---- value_type_property_getter ----

# A plain `@dataclass(frozen=True)` + `@value_type` + a getter-only
# `@property` is valid, behavior-identical CPython (value-vs-reference.md
# §7): bare `v.rad` (no call) invokes the getter on the struct by value.

@dataclass(frozen=True)
@value_type
class Circle:
    r: float

    @property
    def diameter(self) -> float:
        return self.r * 2.0

    @property
    def label(self) -> str:
        return 'circle'


@dataclass(frozen=True)
@value_type
class UnitCircle(Circle):
    pass


@dataclass(frozen=True, order=True)
@value_type
class Meters:
    v: float

    @property
    def centimeters(self) -> float:
        return self.v * 100.0


def circle_area(c: Circle) -> float:
    return 3.0 * c.r * c.r


def test_value_type_property_getter() -> None:
    c = Circle(2.5)
    assert c.r == 2.5
    assert c.diameter == 5.0
    assert c.label == 'circle'
    # getter used inside an expression / passed by value
    assert circle_area(c) == 18.75
    # property on a @value_type base is visible on a derived @value_type
    u = UnitCircle(1.0)
    assert u.diameter == 2.0
    assert u.label == 'circle'
    # composes with order=True / auto eq / auto __hash__
    m = Meters(1.5)
    assert m.centimeters == 150.0
    assert Meters(1.0) == Meters(1.0)
    assert Meters(1.0) < Meters(2.0)


# ---- value_type_as_dict_key ----

# A bare (non-`Ref`) `@value_type` dataclass, frozen with the default
# `eq=True`, is hashable in real CPython from its field tuple -- so it works
# as a `dict`/`set` key directly, no `tuple[int, int]` workaround needed.

@dataclass(frozen=True)
@value_type
class GridPos:
    x: int
    y: int


def test_value_type_as_dict_key() -> None:
    tiles: dict[GridPos, int] = {GridPos(0, 0): 1, GridPos(1, 2): 5}
    assert tiles[GridPos(0, 0)] == 1
    assert tiles[GridPos(1, 2)] == 5
    tiles[GridPos(1, 2)] = 9
    assert tiles[GridPos(1, 2)] == 9
    assert len(tiles) == 2
    assert GridPos(3, 4) not in tiles
    seen: set[GridPos] = {GridPos(0, 0), GridPos(1, 2), GridPos(0, 0)}
    assert len(seen) == 2
    assert GridPos(0, 0) in seen


# ---- dataclass_field_defaults ----

# A dataclass with no explicit __init__ still needs its synthesized
# constructor to honor field defaults, matching an ordinary hand-written
# `__init__`'s own default-parameter support (compiler-internals bug:
# omitting a defaulted field used to be rejected as a missing argument).

@dataclass(frozen=True)
@value_type
class DefaultedPoint:
    x: float = 0.0
    y: float = 1.0


@dataclass(frozen=True)
class DefaultedFoo:
    a: int = 0
    b: str = 'x'


@dataclass
class DefaultedBar:
    x: int
    y: int = 5


def test_dataclass_field_defaults() -> None:
    dp: DefaultedPoint = DefaultedPoint()
    assert dp.x == 0.0
    assert dp.y == 1.0
    dp2: DefaultedPoint = DefaultedPoint(2.0)
    assert dp2.x == 2.0
    assert dp2.y == 1.0
    dp3: DefaultedPoint = DefaultedPoint(2.0, 3.0)
    assert dp3.x == 2.0
    assert dp3.y == 3.0

    foo: DefaultedFoo = DefaultedFoo()
    assert foo.a == 0
    assert foo.b == 'x'
    foo2: DefaultedFoo = DefaultedFoo(a=10)
    assert foo2.a == 10
    assert foo2.b == 'x'

    bar: DefaultedBar = DefaultedBar(x=1)
    assert bar.x == 1
    assert bar.y == 5
    bar2: DefaultedBar = DefaultedBar(1, 9)
    assert bar2.x == 1
    assert bar2.y == 9


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_value_type_dataclass, test_value_type_dataclass.__name__)
    registry.add_test_method(test_value_type_property_getter, test_value_type_property_getter.__name__)
    registry.add_test_method(test_value_type_collection_inference, test_value_type_collection_inference.__name__)
    registry.add_test_method(test_dataclass_equality, test_dataclass_equality.__name__)
    registry.add_test_method(test_dataclass_optional_reference_field_equality, test_dataclass_optional_reference_field_equality.__name__)
    registry.add_test_method(test_dataclass_ordering, test_dataclass_ordering.__name__)
    registry.add_test_method(test_mixed_value_type_str, test_mixed_value_type_str.__name__)
    registry.add_test_method(test_type_value_static_property_divergence, test_type_value_static_property_divergence.__name__)
    registry.add_test_method(test_value_type_as_dict_key, test_value_type_as_dict_key.__name__)
    registry.add_test_method(test_dataclass_field_defaults, test_dataclass_field_defaults.__name__)

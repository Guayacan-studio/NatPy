# natpy-test: kind=case expect=run
# summary: dataclasses.is_dataclass/astuple/replace/asdict -- the wave-0
#   dataclasses reflection builtins, over both @value_type and reference-type
#   dataclasses, including an inherited @value_type base field; replace()
#   evaluates its instance once and its overrides in source order, converts
#   each override to its field's type, and works on `self` and on generics
# exercises: 01-type-system/dataclasses.md, 05-stdlib/scope-triage.md

from __future__ import annotations
from test_registry import ITestRegistry
from dataclasses import dataclass, is_dataclass, astuple, asdict, replace
from typing import cast
from natpy import value_type


# ---- fixtures ----

@dataclass(frozen=True)
@value_type
class Point2D:
    x: float
    y: float


@dataclass(frozen=True)
@value_type
class Point3D(Point2D):
    z: float


@dataclass
class Person:
    name: str
    age: int


class NotADataclass:
    pass


@dataclass(frozen=True)
@value_type
class Row:
    _leave: int
    tag: int
    weight: float


@dataclass(frozen=True)
@value_type
class Counter:
    name: str
    n: int

    def bumped(self) -> Counter:
        return replace(self, n=self.n + 1)

    def renamed(self, name: str) -> Counter:
        return replace(self, n=self.n * 10, name=name)


class Animal:
    def sound(self) -> str:
        return 'generic'


class Dog(Animal):
    def sound(self) -> str:
        return 'woof'


@dataclass
class Kennel:
    pet: Animal | None
    nums: tuple[int, ...]


@dataclass(frozen=True)
@value_type
class Span[T]:
    low: T
    high: T


TRACE: list[str] = []


def traced_row(name: str) -> Row:
    TRACE.append(name)
    return Row(1, 2, 3.0)


def traced_int(name: str, v: int) -> int:
    TRACE.append(name)
    return v


def traced_person(name: str) -> Person:
    TRACE.append(name)
    return Person('Erin', 20)


# ---- is_dataclass ----

def test_is_dataclass() -> None:
    p: Point2D = Point2D(1.0, 2.0)
    person: Person = Person('Alice', 30)
    n: NotADataclass = NotADataclass()
    assert is_dataclass(p)
    assert is_dataclass(person)
    assert not is_dataclass(n)


# ---- astuple ----

def test_astuple() -> None:
    p2: Point2D = Point2D(1.0, 2.0)
    assert astuple(p2) == (1.0, 2.0)

    # inherited @value_type base field -- exercises the recursive
    # base-first field walk (collect_dataclass_fields/collect_value_type_fields)
    p3: Point3D = Point3D(1.0, 2.0, 3.0)
    assert astuple(p3) == (1.0, 2.0, 3.0)

    person: Person = Person('Bob', 25)
    assert astuple(person) == ('Bob', 25)


# ---- replace ----

def test_replace() -> None:
    p: Point2D = Point2D(1.0, 2.0)
    p2: Point2D = replace(p, y=5.0)
    assert p2.x == 1.0
    assert p2.y == 5.0
    assert p.y == 2.0  # original untouched

    p3: Point3D = Point3D(1.0, 2.0, 3.0)
    p3b: Point3D = replace(p3, x=9.0, z=99.0)
    assert p3b.x == 9.0
    assert p3b.y == 2.0
    assert p3b.z == 99.0

    person: Person = Person('Carl', 40)
    person2: Person = replace(person, age=41)
    assert person2.name == 'Carl'
    assert person2.age == 41

    # no overrides at all -- a plain field-for-field copy
    same: Point2D = replace(p)
    assert same.x == 1.0
    assert same.y == 2.0

    # the instance expression runs once, before the overrides, which run in
    # source order whatever their field order
    TRACE.clear()
    r: Row = replace(traced_row('row'), weight=float(traced_int('weight', 7)), _leave=traced_int('leave', 5))
    assert TRACE == ['row', 'weight', 'leave']
    assert r._leave == 5
    assert r.tag == 2
    assert r.weight == 7.0

    TRACE.clear()
    kept: Row = replace(traced_row('row'))
    assert TRACE == ['row']
    assert kept._leave == 1

    TRACE.clear()
    older: Person = replace(traced_person('person'), age=traced_int('age', 21))
    assert TRACE == ['person', 'age']
    assert older.name == 'Erin'
    assert older.age == 21

    c: Counter = Counter('a', 1)
    assert c.bumped().n == 2
    r2: Counter = c.renamed('b')
    assert r2.name == 'b'
    assert r2.n == 10

    k: Kennel = Kennel(None, (1, 2))
    k2: Kennel = replace(k, pet=Dog(), nums=(3, 4, 5))
    pet = k2.pet
    assert pet is not None
    assert pet.sound() == 'woof'
    assert len(k2.nums) == 3
    assert k2.nums[2] == 5

    sp: Span[int] = Span(1, 9)
    sp2: Span[int] = replace(sp, high=20)
    assert sp2.low == 1
    assert sp2.high == 20

    # an override that rebinds the instance's own name: the instance was read first
    h: Person = Person('first', 1)
    other: Person = Person('second', 5)
    h3: Person = replace(h, age=(h := other).age)
    assert h3.name == 'first'
    assert h3.age == 5
    assert h.name == 'second'

    # updating one field of one row of a table
    rows: list[Row] = [Row(0, 0, 0.0), Row(1, 1, 1.0)]
    rows[1] = replace(rows[1], tag=9)
    assert rows[1]._leave == 1
    assert rows[1].tag == 9
    assert rows[0].tag == 0


def person_or_none(age: int) -> Person | None:
    return Person('Eve', age) if age > 0 else None


def replaced_at_its_last_use(kind: int, item: object) -> str:
    person = person_or_none(kind)
    if person is None:
        return 'none'
    if kind == 1:
        return replace(person, age=60).name
    if kind == 2:
        return replace(person).name
    if isinstance(item, Person):
        return replace(item, age=person.age).name
    return 'other'


def test_replace_of_a_narrowed_name() -> None:
    assert [replaced_at_its_last_use(kind, Person('Fay', 1)) for kind in range(4)] == ['none', 'Eve', 'Eve', 'Fay']

    adults = [person for age in range(6) if (person := Person('Gus', age)).age > 3]
    for person in adults:
        assert replace(person, age=0).name == 'Gus'


# ---- asdict ----

def test_asdict() -> None:
    p: Point2D = Point2D(1.0, 2.0)
    d: dict[str, object] = asdict(p)
    assert len(d) == 2
    assert cast(float, d['x']) == 1.0
    assert cast(float, d['y']) == 2.0

    person: Person = Person('Dana', 50)
    pd: dict[str, object] = asdict(person)
    assert len(pd) == 2
    assert cast(str, pd['name']) == 'Dana'
    assert cast(int, pd['age']) == 50


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_is_dataclass, test_is_dataclass.__name__)
    registry.add_test_method(test_astuple, test_astuple.__name__)
    registry.add_test_method(test_replace, test_replace.__name__)
    registry.add_test_method(test_replace_of_a_narrowed_name, test_replace_of_a_narrowed_name.__name__)
    registry.add_test_method(test_asdict, test_asdict.__name__)

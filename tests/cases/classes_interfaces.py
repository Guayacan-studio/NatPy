# natpy-test: kind=case expect=run
# summary: single-inheritance dispatch, interfaces/ABCs, isinstance narrowing, dunder call, and reference-class identity/ordering
# exercises: memory-model.md, classes-inheritance.md, 01-type-system/generics.md, 02-runtime-library/collections.md, 02-runtime-library/strings.md, collections.md, tuple.md, value-vs-reference.md, 05-stdlib/scope-triage.md, bound-method values (obj.method as a value, not called), typing.Callable, functions-and-calls.md, operators-dunders.md, dunder_concepts.h

from __future__ import annotations
from test_registry import ITestRegistry
from abc import ABC, abstractmethod
from typing import Iterable, Mapping, Sequence, Callable, cast
from dataclasses import dataclass
from natpy import value_type


# ---- classes_inheritance ----

class classes_inheritance__Animal:

    def speak(self) -> str:
        return 'Generic'


class classes_inheritance__Dog(classes_inheritance__Animal):

    def speak(self) -> str:
        return 'Bark'


a: classes_inheritance__Animal = classes_inheritance__Dog()


def test_classes_inheritance() -> None:
    assert a.speak() == 'Bark'
    b: classes_inheritance__Animal = classes_inheritance__Animal()
    assert b.speak() == 'Generic'


# ---- interfaces ----

class IBase(ABC):

    @abstractmethod
    def mtd(self, param: float) -> int:
        ...


class Base:
    pass


class A(Base, IBase):
    field1: int

    def __init__(self) -> None:
        self.field1 = 7

    def mtd(self, param: float) -> int:
        return self.field1


obj_a: A = A()


obj_interface: IBase = obj_a


def test_interfaces() -> None:
    assert obj_interface.mtd(3.14) == 7


# ---- abc_interfaces_annotation ----

abc_interfaces_annotation__nums: list[int] = [1, 2, 3]


seq: Sequence[int] = abc_interfaces_annotation__nums


def test_abc_interfaces_annotation() -> None:
    assert len(seq) == 3
    pairs: dict[str, int] = {'x': 1, 'y': 2}
    m: Mapping[str, int] = pairs
    assert len(m) == 2
    uniq: set[int] = {1, 2, 3}
    it: Iterable[int] = uniq
    total: int = 0
    for v in it:
        total = total + v
    assert total == 6


# ---- abc_interfaces_isinstance ----

def is_seq_of_int(x: list[int]) -> bool:
    try:
        return isinstance(x, Sequence[int])
    except TypeError:
        return True


def list_is_not_mapping(x: list[int]) -> bool:
    try:
        return isinstance(x, Mapping[str, int])
    except TypeError:
        return False


def is_mapping_of_str_int(x: dict[str, int]) -> bool:
    try:
        return isinstance(x, Mapping[str, int])
    except TypeError:
        return True


def dict_is_not_sequence(x: dict[str, int]) -> bool:
    try:
        return isinstance(x, Sequence[str])
    except TypeError:
        return False


def is_iterable_of_int(x: set[int]) -> bool:
    try:
        return isinstance(x, Iterable[int])
    except TypeError:
        return True


def set_is_not_mapping(x: set[int]) -> bool:
    try:
        return isinstance(x, Mapping[int, int])
    except TypeError:
        return False


abc_interfaces_isinstance__nums: list[int] = [1, 2, 3]


pairs: dict[str, int] = {'x': 1, 'y': 2}


uniq: set[int] = {1, 2, 3}


def test_abc_interfaces_isinstance() -> None:
    assert is_seq_of_int(abc_interfaces_isinstance__nums)
    assert not list_is_not_mapping(abc_interfaces_isinstance__nums)
    assert is_mapping_of_str_int(pairs)
    assert not dict_is_not_sequence(pairs)
    assert is_iterable_of_int(uniq)
    assert not set_is_not_mapping(uniq)


# ---- isinstance_narrowing ----

class isinstance_narrowing__Animal:

    def speak(self) -> str:
        return '...'


class isinstance_narrowing__Dog(isinstance_narrowing__Animal):

    def speak(self) -> str:
        return 'Bark'

    def fetch(self) -> str:
        return 'Fetch!'


class Cat(isinstance_narrowing__Animal):

    def speak(self) -> str:
        return 'Meow'


def isinstance_narrowing__describe(a: isinstance_narrowing__Animal) -> str:
    if isinstance(a, isinstance_narrowing__Dog):
        return a.fetch()
    return a.speak()


d: isinstance_narrowing__Animal = isinstance_narrowing__Dog()


def test_isinstance_narrowing() -> None:
    assert isinstance_narrowing__describe(d) == 'Fetch!'
    a: isinstance_narrowing__Animal = isinstance_narrowing__Animal()
    assert isinstance_narrowing__describe(a) == '...'
    nums: list[int] = [1, 2, 3]
    assert isinstance(nums, list)
    pairs: dict[str, int] = {'x': 1}
    assert isinstance(pairs, dict)
    uniq: set[int] = {1, 2, 3}
    assert isinstance(uniq, set)
    frozen: frozenset[int] = frozenset({1, 2, 3})
    assert isinstance(frozen, frozenset)
    dog: isinstance_narrowing__Animal = isinstance_narrowing__Dog()
    cat: isinstance_narrowing__Animal = Cat()
    plain: isinstance_narrowing__Animal = isinstance_narrowing__Animal()
    assert isinstance(dog, (isinstance_narrowing__Dog, Cat))
    assert isinstance(cat, (isinstance_narrowing__Dog, Cat))
    assert not isinstance(plain, (isinstance_narrowing__Dog, Cat))
    assert isinstance(dog, (Cat, isinstance_narrowing__Animal))
    assert isinstance(nums, (dict, list))
    assert not isinstance(pairs, (list, set))


# ---- isinstance_tuple ----

point: tuple[int, int] = (3, 4)


record: tuple[int, str, float] = (1, 'alice', 9.5)


isinstance_tuple__nums: list[int] = [1, 2, 3]


def test_isinstance_tuple() -> None:
    assert isinstance(point, tuple)
    assert isinstance(record, tuple)
    assert not isinstance(isinstance_tuple__nums, tuple)
    assert isinstance(point, (tuple, list))
    assert isinstance(isinstance_tuple__nums, (tuple, list))
    assert not isinstance(isinstance_tuple__nums, (tuple, dict))


# ---- boxing_isinstance_narrowing ----

@dataclass(frozen=True)
@value_type
class boxing_isinstance_narrowing__Point:
    x: float
    y: float

    def norm2(self) -> float:
        return self.x * self.x + self.y * self.y


@dataclass(frozen=True)
@value_type
class Tag:
    name: str


class Holder:
    payload: object

    def __init__(self, payload: object) -> None:
        self.payload = payload


def sum_x(items: list[object]) -> float:
    total: float = 0.0
    for it in items:
        if isinstance(it, boxing_isinstance_narrowing__Point):
            total = total + it.x
    return total


def boxing_isinstance_narrowing__describe(o: object) -> str:
    if isinstance(o, boxing_isinstance_narrowing__Point):
        return 'point'
    if isinstance(o, Tag):
        return 'tag'
    return 'other'


def test_boxing_isinstance_narrowing() -> None:
    p = boxing_isinstance_narrowing__Point(1.0, 2.0)
    o: object = cast(object, p)
    back: boxing_isinstance_narrowing__Point = cast(boxing_isinstance_narrowing__Point, o)
    assert back.x == 1.0
    assert back.y == 2.0
    assert back == p
    boxed: object = boxing_isinstance_narrowing__Point(3.0, 4.0)
    hits: int = 0
    if isinstance(boxed, boxing_isinstance_narrowing__Point):
        assert boxed.x == 3.0
        assert boxed.y == 4.0
        assert boxed.norm2() == 25.0
        assert boxed == boxing_isinstance_narrowing__Point(3.0, 4.0)
        h = Holder(cast(object, boxed))
        again: boxing_isinstance_narrowing__Point = cast(boxing_isinstance_narrowing__Point, h.payload)
        assert again.norm2() == 25.0
        hits = hits + 1
    assert hits == 1
    round_tripped: boxing_isinstance_narrowing__Point = cast(boxing_isinstance_narrowing__Point, boxed)
    assert round_tripped.x == 3.0
    other: object = Tag('origin')
    assert boxing_isinstance_narrowing__describe(other) == 'tag'
    assert boxing_isinstance_narrowing__describe(boxed) == 'point'
    boxed_int: object = 7
    assert boxing_isinstance_narrowing__describe(boxed_int) == 'other'
    if isinstance(other, Tag):
        assert other.name == 'origin'
    maybe: object = boxing_isinstance_narrowing__Point(6.0, 8.0)
    assert isinstance(maybe, boxing_isinstance_narrowing__Point)
    assert maybe.norm2() == 100.0
    mixed: list[object] = list()
    mixed.append(boxing_isinstance_narrowing__Point(1.5, 0.0))
    mixed.append(Tag('t'))
    mixed.append(3)
    mixed.append(boxing_isinstance_narrowing__Point(2.5, 0.0))
    assert sum_x(mixed) == 4.0


# ---- object_repr_dispatch ----

@dataclass(frozen=True)
@value_type
class object_repr_dispatch__Point:
    x: int
    y: int

    def __repr__(self) -> str:
        return 'object_repr_dispatch__Point(' + str(self.x) + ', ' + str(self.y) + ')'


class Named:
    label: str

    def __init__(self, label: str) -> None:
        self.label = label

    def __repr__(self) -> str:
        return 'Named(' + self.label + ')'


class Voiced:

    def __repr__(self) -> str:
        return 'Voiced-repr'

    def __str__(self) -> str:
        return 'Voiced-str'


class Plain:
    pass


def consume(o: object) -> None:
    print(o)


def test_object_repr_dispatch() -> None:
    i: object = 42
    assert str(i) == '42'
    assert repr(i) == '42'
    f: object = 3.5
    assert str(f) == '3.5'
    b: object = True
    assert str(b) == 'True'
    assert repr(b) == 'True'
    s: object = 'hi'
    assert str(s) == 'hi'
    assert repr(s) == "'hi'"
    p: object = object_repr_dispatch__Point(1, 2)
    assert str(p) == 'object_repr_dispatch__Point(1, 2)'
    assert repr(p) == 'object_repr_dispatch__Point(1, 2)'
    assert str(object_repr_dispatch__Point(3, 4)) == 'object_repr_dispatch__Point(3, 4)'
    n: object = Named('z')
    assert str(n) == 'Named(z)'
    assert repr(n) == 'Named(z)'
    v: object = Voiced()
    assert str(v) == 'Voiced-str'
    assert repr(v) == 'Voiced-repr'
    q: object = Plain()
    assert 'Plain object at 0x' in repr(q)
    assert '<' in repr(q)
    assert '>' in repr(q)
    assert str(q) == repr(q)
    items: list[object] = list()
    items.append(7)
    items.append('two')
    items.append(object_repr_dispatch__Point(5, 6))
    items.append(Named('w'))
    assert str(items) == "[7, 'two', object_repr_dispatch__Point(5, 6), Named(w)]"
    consume(42)
    consume(3.5)
    consume('hi')
    consume(object_repr_dispatch__Point(8, 9))
    consume(Named('y'))
    print(i, f, b, s, p, n, v)


# ---- bound_method_callable ----

class Counter:
    _n: int

    def __init__(self, start: int) -> None:
        self._n = start

    def get(self) -> int:
        return self._n


def apply_nothing(f: Callable[[], int]) -> int:
    return f()


def test_bound_method_callable() -> None:
    c = Counter(99)
    g = c.get
    r = apply_nothing(g)
    assert r == 99


# ---- dunder_call ----

class Multiplier:
    factor: int

    def __init__(self, factor: int) -> None:
        self.factor = factor

    def __call__(self, x: int) -> int:
        return x * self.factor


triple: Multiplier = Multiplier(3)


result: int = triple(7)


def test_dunder_call() -> None:
    assert result == 21
    doubler: Multiplier = Multiplier(2)
    assert doubler(10) == 20


# ---- reference_class_custom_eq_lt ----

class Money:
    cents: int

    def __init__(self, cents: int) -> None:
        self.cents = cents

    def __eq__(self, other: Money) -> bool:
        return self.cents == other.cents

    def __lt__(self, other: Money) -> bool:
        return self.cents < other.cents

    def __le__(self, other: Money) -> bool:
        return self.cents <= other.cents

    def __gt__(self, other: Money) -> bool:
        return self.cents > other.cents

    def __ge__(self, other: Money) -> bool:
        return self.cents >= other.cents


class PlainBox:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


class reference_class_custom_eq_lt__Animal:

    def __eq__(self, other: reference_class_custom_eq_lt__Animal) -> bool:
        return True


class reference_class_custom_eq_lt__Dog(reference_class_custom_eq_lt__Animal):
    pass


class base_eq__Animal:
    legs: int

    def __init__(self, legs: int) -> None:
        self.legs = legs

    def __eq__(self, other: base_eq__Animal) -> bool:
        return self.legs == other.legs


class base_eq__Dog(base_eq__Animal):
    def __init__(self) -> None:
        super().__init__(4)


class base_eq__Cat(base_eq__Animal):
    def __init__(self) -> None:
        super().__init__(4)


class base_eq__Bird(base_eq__Animal):
    def __init__(self) -> None:
        super().__init__(2)


def test_base_declared_eq_between_siblings() -> None:
    dog: base_eq__Dog = base_eq__Dog()
    cat: base_eq__Cat = base_eq__Cat()
    bird: base_eq__Bird = base_eq__Bird()
    # Through `object` the comparison dispatches dynamically to the base-declared __eq__.
    dog_obj: object = dog
    cat_obj: object = cat
    bird_obj: object = bird
    assert dog_obj == cat_obj
    assert cat_obj == dog_obj
    assert not (dog_obj == bird_obj)
    assert dog_obj != bird_obj
    same: object = base_eq__Dog()
    assert dog_obj == same
    # Through the declaring base type.
    a: base_eq__Animal = dog
    b: base_eq__Animal = cat
    assert a == b
    assert not (a == bird)


def test_reference_class_custom_eq_lt() -> None:
    m1: Money = Money(500)
    m2: Money = Money(500)
    m3: Money = Money(199)
    assert m1 == m2
    assert not m1 != m2
    assert m3 < m1
    assert m3 <= m1
    assert m1 <= m2
    assert m1 > m3
    assert m1 >= m2
    b1: PlainBox = PlainBox(9)
    b2: PlainBox = PlainBox(9)
    assert b1 != b2
    assert b1 == b1
    d1: reference_class_custom_eq_lt__Dog = reference_class_custom_eq_lt__Dog()
    a1: reference_class_custom_eq_lt__Animal = d1
    d2: reference_class_custom_eq_lt__Dog = reference_class_custom_eq_lt__Dog()
    assert a1 == d2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_classes_inheritance, test_classes_inheritance.__name__)
    registry.add_test_method(test_interfaces, test_interfaces.__name__)
    registry.add_test_method(test_abc_interfaces_annotation, test_abc_interfaces_annotation.__name__)
    registry.add_test_method(test_abc_interfaces_isinstance, test_abc_interfaces_isinstance.__name__)
    registry.add_test_method(test_isinstance_narrowing, test_isinstance_narrowing.__name__)
    registry.add_test_method(test_isinstance_tuple, test_isinstance_tuple.__name__)
    registry.add_test_method(test_boxing_isinstance_narrowing, test_boxing_isinstance_narrowing.__name__)
    registry.add_test_method(test_object_repr_dispatch, test_object_repr_dispatch.__name__)
    registry.add_test_method(test_bound_method_callable, test_bound_method_callable.__name__)
    registry.add_test_method(test_dunder_call, test_dunder_call.__name__)
    registry.add_test_method(test_reference_class_custom_eq_lt, test_reference_class_custom_eq_lt.__name__)
    registry.add_test_method(test_base_declared_eq_between_siblings, test_base_declared_eq_between_siblings.__name__)

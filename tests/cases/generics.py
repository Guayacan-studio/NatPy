# natpy-test: kind=case expect=run
# summary: PEP 695 generic classes/functions: bounds, defaults, inheritance, multiple params, nesting, and ref/value type args
# exercises: 01-type-system/generics.md, classes-inheritance.md, memory-model.md, value-vs-reference.md

from __future__ import annotations

from typing import Callable
from test_registry import ITestRegistry
from dataclasses import dataclass
from natpy import value_type
from abc import ABC, abstractmethod
from collections.abc import Sequence


# ---- generics ----

class generics__Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def get(self) -> T:
        return self.value

    def set(self, value: T) -> None:
        self.value = value


@value_type
@dataclass(frozen=True)
class Pair[T]:
    first: T
    second: T


def generics__first_of[T](items: list[T]) -> T:
    return items[0]


generics__b: generics__Box[int] = generics__Box(5)


def test_generics() -> None:
    assert generics__b.get() == 5
    generics__b.set(6)
    assert generics__b.get() == 6
    s: generics__Box[str] = generics__Box('hello')
    assert s.get() == 'hello'
    s.set('world')
    assert s.get() == 'world'
    p_int: Pair[int] = Pair(1, 2)
    assert p_int.first == 1
    assert p_int.second == 2
    p_str: Pair[str] = Pair('a', 'generics__b')
    assert p_str.first == 'a'
    assert p_str.second == 'generics__b'
    nums: list[int] = [10, 20, 30]
    assert generics__first_of(nums) == 10
    words: list[str] = ['x', 'y']
    assert generics__first_of(words) == 'x'


# ---- generics_bounded ----

class generics_bounded__Ordered(ABC):

    @abstractmethod
    def key(self) -> int:
        ...


class IntHolder(generics_bounded__Ordered):
    value: int

    def __init__(self, value: int) -> None:
        self.value = value

    def key(self) -> int:
        return self.value


class generics_bounded__Box[T: generics_bounded__Ordered]:
    item: T

    def __init__(self, item: T) -> None:
        self.item = item

    def get(self) -> T:
        return self.item

    def key_of(self) -> int:
        return self.item.key()


def larger_key[T: generics_bounded__Ordered](a: T, b: T) -> int:
    if a.key() > b.key():
        return a.key()
    return b.key()


b1: generics_bounded__Box[IntHolder] = generics_bounded__Box(IntHolder(5))


b2: generics_bounded__Box[IntHolder] = generics_bounded__Box(IntHolder(9))


def test_generics_bounded() -> None:
    assert b1.get().key() == 5
    assert b1.key_of() == 5
    assert b2.key_of() == 9
    assert larger_key(IntHolder(3), IntHolder(7)) == 7
    assert larger_key(IntHolder(9), IntHolder(2)) == 9


# ---- generics_defaulted ----

class generics_defaulted__Box[T = int]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def get(self) -> T:
        return self.value

    def set(self, value: T) -> None:
        self.value = value


generics_defaulted__b: generics_defaulted__Box = generics_defaulted__Box(5)


class generics_defaulted__Table[D, K = int, L = list[str]]:
    _rows: Callable[[], list[D]]
    _key: Callable[[D], K] | None
    _labels: L | None

    def __init__(self, rows: Callable[[], list[D]], key: Callable[[D], K] | None = None, labels: L | None = None) -> None:
        self._rows = rows
        self._key = key
        self._labels = labels

    def size(self) -> int:
        return len(self._rows()) + (0 if self._labels is None else 10)


class generics_defaulted__Words(generics_defaulted__Table[str]):
    def __init__(self) -> None:
        super().__init__(lambda: ['a', 'b', 'c'], None, ['x'])


class generics_defaulted__Source:
    def rows(self) -> list[int]:
        return [1, 2]

    def key(self, row: int) -> int:
        return row * 2


def generics_defaulted__table_of[T](row: T) -> generics_defaulted__Table[T]:
    return generics_defaulted__Table[T](lambda: [row])


def test_generics_defaulted() -> None:
    assert generics_defaulted__b.get() == 5
    generics_defaulted__b.set(6)
    assert generics_defaulted__b.get() == 6
    s: generics_defaulted__Box[str] = generics_defaulted__Box[str]('hello')
    assert s.get() == 'hello'
    s.set('world')
    assert s.get() == 'world'
    # `Table[int]` leaves out the defaulted parameters: it is `Table[int, int, list[str]]`.
    source = generics_defaulted__Source()
    short = generics_defaulted__Table[int](source.rows)
    full: generics_defaulted__Table[int, int, list[str]] = short
    keyed = generics_defaulted__Table[int, int](source.rows, source.key, ['y'])
    assert (full.size(), keyed.size(), generics_defaulted__Words().size()) == (2, 12, 13)
    assert generics_defaulted__table_of('q').size() == 1
    tables: dict[str, generics_defaulted__Table[int]] = {'short': short, 'keyed': keyed}
    assert sorted([t.size() for t in tables.values()]) == [2, 12]


# ---- generics_functions ----

class generics_functions__Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def get(self) -> T:
        return self.value


def pair_up[T](a: T, b: T) -> list[T]:
    return [a, b]


def generics_functions__first_of[T](items: list[T]) -> T:
    return items[0]


def first_of_pair[T](a: T, b: T) -> T:
    return generics_functions__first_of(pair_up(a, b))


def make_box[T](value: T) -> generics_functions__Box[T]:
    return generics_functions__Box(value)


pair_ints: list[int] = pair_up(1, 2)


def test_generics_functions() -> None:
    assert len(pair_ints) == 2
    assert pair_ints[0] == 1
    assert pair_ints[1] == 2
    pair_strs: list[str] = pair_up('x', 'y')
    assert len(pair_strs) == 2
    assert pair_strs[0] == 'x'
    assert pair_strs[1] == 'y'
    assert first_of_pair(3, 4) == 3
    assert first_of_pair('p', 'q') == 'p'
    b_int: generics_functions__Box[int] = make_box(7)
    assert b_int.get() == 7
    b_str: generics_functions__Box[str] = make_box('hi')
    assert b_str.get() == 'hi'


# ---- generics_inheritance ----

class Container[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def get(self) -> T:
        return self.value

    def label(self) -> str:
        return 'Container'


class IntBox(Container[int]):

    def __init__(self, value: int) -> None:
        super().__init__(value)

    def label(self) -> str:
        return 'IntBox'

    def doubled(self) -> int:
        return self.get() + self.get()


ib: IntBox = IntBox(21)


def test_generics_inheritance() -> None:
    assert ib.get() == 21
    assert ib.label() == 'IntBox'
    assert ib.doubled() == 42
    base_ref: Container[int] = ib
    assert base_ref.label() == 'IntBox'
    assert base_ref.get() == 21
    plain: Container[int] = Container(5)
    assert plain.label() == 'Container'
    assert plain.get() == 5


# ---- generics_methods ----

class generics_methods__Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def get(self) -> T:
        return self.value

    def equals(self, other: T) -> bool:
        return self.value == other

    def describe(self) -> str:
        if self.equals(self.value):
            return 'self-equal'
        return 'broken'

    def combine(self, other: generics_methods__Box[T]) -> T:
        if self.equals(other.get()):
            return self.value
        return other.get()

    def repeated(self, count: int) -> list[T]:
        out: list[T] = []
        i: int = 0
        while i < count:
            out.append(self.value)
            i = i + 1
        return out

    def swap_in(self, replacement: T) -> T:
        previous: T = self.value
        self.value = replacement
        return previous


# `less_than` orders its `T`, so `T` names the closed set of types this class
# admits (generics.md §6) rather than being unbounded -- an unbounded type
# parameter has no `<` at all (§3).
class generics_methods__Ordered[T: (int, str)]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def less_than(self, other: T) -> bool:
        return self.value < other


b_int: generics_methods__Box[int] = generics_methods__Box(5)


def test_generics_methods() -> None:
    assert b_int.equals(5)
    assert not b_int.equals(6)
    assert b_int.describe() == 'self-equal'
    other_int: generics_methods__Box[int] = generics_methods__Box(9)
    assert b_int.combine(other_int) == 9
    assert b_int.combine(b_int) == 5
    rep: list[int] = b_int.repeated(3)
    assert len(rep) == 3
    assert rep[0] == 5
    assert rep[1] == 5
    assert rep[2] == 5
    prev: int = b_int.swap_in(42)
    assert prev == 5
    assert b_int.get() == 42
    b_str: generics_methods__Box[str] = generics_methods__Box('a')
    assert b_str.equals('a')
    assert not b_str.equals('z')
    rep_str: list[str] = b_str.repeated(2)
    assert len(rep_str) == 2
    assert rep_str[0] == 'a'
    assert rep_str[1] == 'a'
    ord_int: generics_methods__Ordered[int] = generics_methods__Ordered(3)
    assert ord_int.less_than(10)
    assert not ord_int.less_than(1)


# ---- generics_multi_param ----

class Entry[K, V]:
    key: K
    value: V

    def __init__(self, key: K, value: V) -> None:
        self.key = key
        self.value = value

    def key_matches(self, candidate: K) -> bool:
        return self.key == candidate

    def rekeyed(self, new_key: K) -> Entry[K, V]:
        return Entry(new_key, self.value)


@value_type
@dataclass(frozen=True)
class Coord[K, V]:
    row: K
    col: V


e: Entry[str, int] = Entry('age', 30)


def test_generics_multi_param() -> None:
    assert e.key == 'age'
    assert e.value == 30
    assert e.key_matches('age')
    assert not e.key_matches('name')
    e2: Entry[str, int] = e.rekeyed('years')
    assert e2.key == 'years'
    assert e2.value == 30
    assert e.key == 'age'
    c: Coord[int, str] = Coord(1, 'b')
    assert c.row == 1
    assert c.col == 'b'
    c2: Coord[int, str] = Coord(1, 'b')
    assert c == c2
    c3: Coord[int, str] = Coord(2, 'b')
    assert c != c3


# ---- generics_nested ----

class generics_nested__Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def get(self) -> T:
        return self.value


class Bag[T]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def add(self, item: T) -> None:
        self.items.append(item)

    def total_count(self) -> int:
        return len(self.items)

    def all(self) -> list[T]:
        return self.items


lb: generics_nested__Box[list[int]] = generics_nested__Box([1, 2, 3])


inner_list: list[int] = lb.get()


def test_generics_nested() -> None:
    assert len(inner_list) == 3
    assert inner_list[0] == 1
    assert inner_list[1] == 2
    assert inner_list[2] == 3
    bag: Bag[str] = Bag()
    assert bag.total_count() == 0
    bag.add('a')
    bag.add('b')
    assert bag.total_count() == 2
    bag_items: list[str] = bag.all()
    assert len(bag_items) == 2
    assert bag_items[0] == 'a'
    assert bag_items[1] == 'b'
    bag_int: Bag[int] = Bag()
    bag_int.add(10)
    bag_int.add(20)
    bag_int.add(30)
    bag_int_items: list[int] = bag_int.all()
    assert len(bag_int_items) == 3
    assert bag_int_items[0] == 10
    assert bag_int_items[1] == 20
    assert bag_int_items[2] == 30
    inner: generics_nested__Box[int] = generics_nested__Box(5)
    outer: generics_nested__Box[generics_nested__Box[int]] = generics_nested__Box(inner)
    assert outer.get().get() == 5


# ---- generics_ref_typearg ----

class Counter:
    count: int

    def __init__(self, count: int) -> None:
        self.count = count

    def increment(self) -> None:
        self.count = self.count + 1


class generics_ref_typearg__Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def get(self) -> T:
        return self.value

    def set(self, value: T) -> None:
        self.value = value


c: Counter = Counter(0)


generics_ref_typearg__box: generics_ref_typearg__Box[Counter] = generics_ref_typearg__Box(c)


def test_generics_ref_typearg() -> None:
    generics_ref_typearg__box.get().increment()
    assert c.count == 1
    c.increment()
    assert generics_ref_typearg__box.get().count == 2
    other: Counter = Counter(100)
    generics_ref_typearg__box.set(other)
    assert generics_ref_typearg__box.get().count == 100
    assert c.count == 2
    other.increment()
    assert generics_ref_typearg__box.get().count == 101


# ---- generics_value_typearg ----

@dataclass(frozen=True)
@value_type
class Point2D:
    x: float
    y: float


class generics_value_typearg__Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def get(self) -> T:
        return self.value

    def set(self, value: T) -> None:
        self.value = value

    def equals(self, other: T) -> bool:
        return self.value == other


p1: Point2D = Point2D(1.0, 2.0)


p2: Point2D = Point2D(1.0, 2.0)


p3: Point2D = Point2D(3.0, 4.0)


generics_value_typearg__box: generics_value_typearg__Box[Point2D] = generics_value_typearg__Box(p1)


def test_generics_value_typearg() -> None:
    assert generics_value_typearg__box.get() == p1
    assert generics_value_typearg__box.equals(p2)
    assert not generics_value_typearg__box.equals(p3)
    snapshot: Point2D = generics_value_typearg__box.get()
    generics_value_typearg__box.set(p3)
    assert snapshot == p1
    assert snapshot != p3
    assert generics_value_typearg__box.get() == p3
    box2: generics_value_typearg__Box[Point2D] = generics_value_typearg__Box(p3)
    assert box2.equals(p3)
    assert not box2.equals(p1)
    assert generics_value_typearg__box.get() == box2.get()


# ---- generics_subscript_call ----

class generics_subscript_call__Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def get(self) -> T:
        return self.value


@value_type
@dataclass(frozen=True)
class Point:
    x: int
    y: int


def unwrap[T](b: generics_subscript_call__Box[T]) -> T:
    return b.get()


class Wrapper[T]:

    def mtd(self, s: T) -> T:
        return s


class Animal:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


def check_str_through_chain() -> None:
    a = Wrapper[str]().mtd('test')
    assert a == 'test'
    assert a + '!' == 'test!'


def check_int_through_chain() -> None:
    n = Wrapper[int]().mtd(41)
    assert n + 1 == 42


def check_custom_class_through_chain() -> None:
    got = Wrapper[Animal]().mtd(Animal('Rex'))
    assert isinstance(got, Animal)
    assert got.name == 'Rex'


def test_generics_subscript_call() -> None:
    b = generics_subscript_call__Box[int](5)
    assert b.get() == 5
    s = generics_subscript_call__Box[str]('hello')
    assert s.get() == 'hello'
    p = generics_subscript_call__Box[Point](Point(1, 2))
    assert p.get().x == 1
    assert p.get().y == 2
    b2: generics_subscript_call__Box[int] = generics_subscript_call__Box[int](7)
    assert b2.get() == 7
    assert unwrap(generics_subscript_call__Box[int](99)) == 99
    check_str_through_chain()
    check_int_through_chain()
    check_custom_class_through_chain()


# ---- generics_super_non_init_method ----

# A generic class subclassing a generic base, overriding a method OTHER than
# __init__ and calling super().<method>() from it -- unlike every other
# super() use in this file, which only ever calls super().__init__() from
# __init__ itself.

class generics_super_non_init_method__Bag[T]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def append(self, item: T) -> None:
        self.items.append(item)

    def __len__(self) -> int:
        return len(self.items)

    def __getitem__(self, i: int) -> T:
        return self.items[i]


class generics_super_non_init_method__ObservableList[T](generics_super_non_init_method__Bag[T]):
    append_count: int

    def __init__(self) -> None:
        super().__init__()
        self.append_count = 0

    def append(self, item: T) -> None:
        super().append(item)
        self.append_count = self.append_count + 1


def test_generics_super_non_init_method() -> None:
    ol: generics_super_non_init_method__ObservableList[int] = generics_super_non_init_method__ObservableList()
    ol.append(1)
    ol.append(2)
    assert ol.append_count == 2
    assert len(ol) == 2
    assert ol[0] == 1
    assert ol[1] == 2



# ---- generics_self_slice ----

# Slicing a `list[T]` field inside a method of a generic class, with
# variable bounds (`self.items[b:end]`).

class generics_self_slice__MyList[T]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def append(self, item: T) -> None:
        self.items.append(item)

    def rebuild(self, a: int, b: int) -> list[T]:
        zero = 0
        end = len(self.items)
        y: list[T] = self.items[zero:a]
        y.extend(self.items[b:end])
        return y


def test_generics_self_slice() -> None:
    m: generics_self_slice__MyList[int] = generics_self_slice__MyList()
    m.append(1)
    m.append(2)
    m.append(3)
    m.append(4)
    m.append(5)
    r = m.rebuild(1, 3)
    assert len(r) == 3
    assert r[0] == 1
    assert r[1] == 4
    assert r[2] == 5


@dataclass(frozen=True)
class generics_bare_empty_list__ListPair[T]:
    a: list[T]
    b: list[T]


@dataclass(frozen=True)
class generics_bare_empty_list__SeqPair[T]:
    a: Sequence[T]
    b: Sequence[T]


def test_generics_bare_empty_list_field() -> None:
    # A generic dataclass's constructor must infer a bare `[]` argument's
    # element type against the class's own type parameter, exactly like a
    # non-generic dataclass already does -- both for a `list[T]` field and
    # (a separate codegen path) a `Sequence[T]` field.
    p = generics_bare_empty_list__ListPair[int]([1, 2], [])
    assert len(p.a) == 2
    assert len(p.b) == 0

    sp = generics_bare_empty_list__SeqPair[int]([1, 2, 3], [])
    assert len(sp.a) == 3
    assert len(sp.b) == 0


# ---- generics_member_template ----
# A member template's body uses classes of this module that sort (and are emitted) after its own class.

class generics_member_template__Slot:
    touched: int

    def __init__(self) -> None:
        self.touched = 0

    def touch(self) -> None:
        self.touched += 1


class generics_member_template__Thing[T](generics_member_template__Slot):
    owner: generics_member_template__Owner
    value: T

    def __init__(self, owner: generics_member_template__Owner, value: T) -> None:
        super().__init__()
        self.owner = owner
        self.value = value


class generics_member_template__Group:
    slots: list[generics_member_template__Slot]

    def __init__(self) -> None:
        self.slots = []

    def add(self, s: generics_member_template__Slot) -> None:
        s.touch()
        self.slots.append(s)


class generics_member_template__Owner:
    members: generics_member_template__Group

    def __init__(self) -> None:
        self.members = generics_member_template__Group()

    def group(self) -> generics_member_template__Group:
        return self.members

    def make[R](self, value: R, times: int = 1) -> generics_member_template__Thing[R]:
        made = generics_member_template__Thing[R](self, value)
        for _ in range(times):
            self.group().add(made)
        return made

    @staticmethod
    def detached[R](value: R) -> generics_member_template__Thing[R]:
        return generics_member_template__Thing[R](generics_member_template__Owner(), value)


@value_type
@dataclass(frozen=True)
class generics_member_template__Maker:
    tag: int

    def wrap[R](self, owner: generics_member_template__Owner, value: R) -> generics_member_template__Thing[R]:
        made = generics_member_template__Thing[R](owner, value)
        owner.group().add(made)
        return made



class generics_member_template__Bin[T]:
    item: T

    def __init__(self, item: T) -> None:
        self.item = item

    def file(self, owner: generics_member_template__Owner) -> generics_member_template__Slot:
        s = generics_member_template__Slot()
        owner.group().add(s)
        return s

    def pair[U](self, owner: generics_member_template__Owner, other: U) -> generics_member_template__Thing[U]:
        return owner.make(other)


def test_generics_member_template() -> None:
    owner = generics_member_template__Owner()
    a = owner.make(42)
    b = owner.make("hi", 2)
    assert a.value == 42 and a.owner is owner and a.touched == 1
    assert b.value == "hi" and b.touched == 2
    assert len(owner.group().slots) == 3
    c = generics_member_template__Owner.detached(1.5)
    assert c.value == 1.5 and c.touched == 0
    d = generics_member_template__Maker(7).wrap(owner, [1, 2])
    assert d.value == [1, 2] and d.touched == 1
    assert len(owner.group().slots) == 4
    bin_ = generics_member_template__Bin[int](9)
    assert bin_.file(owner).touched == 1
    assert bin_.pair(owner, "x").value == "x"
    assert bin_.item == 9 and len(owner.group().slots) == 6


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_generics, test_generics.__name__)
    registry.add_test_method(test_generics_bounded, test_generics_bounded.__name__)
    registry.add_test_method(test_generics_defaulted, test_generics_defaulted.__name__)
    registry.add_test_method(test_generics_functions, test_generics_functions.__name__)
    registry.add_test_method(test_generics_inheritance, test_generics_inheritance.__name__)
    registry.add_test_method(test_generics_super_non_init_method, test_generics_super_non_init_method.__name__)
    registry.add_test_method(test_generics_self_slice, test_generics_self_slice.__name__)
    registry.add_test_method(test_generics_methods, test_generics_methods.__name__)
    registry.add_test_method(test_generics_multi_param, test_generics_multi_param.__name__)
    registry.add_test_method(test_generics_nested, test_generics_nested.__name__)
    registry.add_test_method(test_generics_ref_typearg, test_generics_ref_typearg.__name__)
    registry.add_test_method(test_generics_value_typearg, test_generics_value_typearg.__name__)
    registry.add_test_method(test_generics_subscript_call, test_generics_subscript_call.__name__)
    registry.add_test_method(test_generics_bare_empty_list_field, test_generics_bare_empty_list_field.__name__)
    registry.add_test_method(test_generics_member_template, test_generics_member_template.__name__)

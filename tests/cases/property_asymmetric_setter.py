# natpy-test: kind=case expect=run
# summary: asymmetric @property -- the setter's value type differs from the getter's return type
#   (as mypy allows): `T | None` getter over a `T` setter and the reverse, an `Iterable[T]` setter
#   behind a `list[T]` getter, augmented assignment reading through the getter and writing through
#   the setter, tuple-unpacking targets, inheritance/override with `super()`, a generic class, and
#   the class-level descriptor's `fset`/`__set__` taking the setter's type
# exercises: classes-inheritance.md §7
from __future__ import annotations
from test_registry import ITestRegistry
from typing import Iterable, cast


class Item:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag


# ---- `T | None` getter over a `T` setter ----


class Host:
    __items: list[Item]

    def __init__(self) -> None:
        self.__items = []

    @property
    def content(self) -> Item | None:
        return self.__items[0] if self.__items else None

    @content.setter
    def content(self, value: Item) -> None:
        self._set_content(value)

    def _set_content(self, value: Item) -> None:
        self.__items[:] = [value]


def test_nullable_getter_non_nullable_setter() -> None:
    h = Host()
    assert h.content is None
    a = Item("a")
    h.content = a
    assert h.content is a
    b = Item("b")
    h.content, n = b, 3
    assert h.content is b
    assert n == 3
    current = h.content
    assert current is not None
    assert current.tag == "b"


# ---- `T` getter over a `T | None` setter (None resets to a default) ----


class Named:
    _name: str

    def __init__(self) -> None:
        self._name = "anon"

    @property
    def name(self) -> str:
        return self._name

    @name.setter
    def name(self, value: str | None) -> None:
        self._name = value if value is not None else "anon"


def test_non_nullable_getter_nullable_setter() -> None:
    n = Named()
    n.name = "bob"
    assert n.name == "bob"
    assert len(n.name) == 3
    n.name = None
    assert n.name == "anon"
    n.name += "!"
    assert n.name == "anon!"


# ---- `list[T]` getter over an `Iterable[T]` setter, and augmented assignment ----


class Bag:
    _values: list[int]
    sets: int

    def __init__(self) -> None:
        self._values = []
        self.sets = 0

    @property
    def values(self) -> list[int]:
        return list(self._values)

    @values.setter
    def values(self, source: Iterable[int]) -> None:
        self.sets += 1
        self._values = sorted(source)


class Counter:
    _count: int | None

    def __init__(self) -> None:
        self._count = None

    @property
    def count(self) -> int:
        current = self._count
        return current if current is not None else 0

    @count.setter
    def count(self, value: int | None) -> None:
        self._count = value


def test_iterable_setter_and_augmented_assignment() -> None:
    bag = Bag()
    bag.values = {3, 1, 2}
    assert bag.values == [1, 2, 3]
    bag.values = [5, 4]
    assert bag.values == [4, 5]
    bag.values += [0]
    assert bag.values == [0, 4, 5]
    assert bag.sets == 3
    c = Counter()
    c.count += 5
    c.count *= 3
    assert c.count == 15
    c.count = None
    assert c.count == 0


# ---- inheritance: an inherited asymmetric property, and an override delegating to super() ----


class LoggedHost(Host):
    log: list[str]

    def __init__(self) -> None:
        super().__init__()
        self.log = []

    @property
    def content(self) -> Item | None:
        return super().content

    @content.setter
    def content(self, value: Item) -> None:
        self.log.append(value.tag)
        self._set_content(value)


class PlainChild(Host):
    pass


def test_inherited_and_overridden() -> None:
    child = PlainChild()
    child.content = Item("c")
    got = child.content
    assert got is not None and got.tag == "c"
    logged = LoggedHost()
    base: Host = logged
    base.content = Item("x")
    logged.content = Item("y")
    assert logged.log == ["x", "y"]
    last = base.content
    assert last is not None and last.tag == "y"


# ---- a generic class ----


class Slot[T]:
    _value: T | None

    def __init__(self) -> None:
        self._value = None

    @property
    def value(self) -> T | None:
        return self._value

    @value.setter
    def value(self, v: T) -> None:
        self._value = v


def test_generic_asymmetric() -> None:
    s = Slot[int]()
    assert s.value is None
    s.value = 4
    assert s.value == 4
    t = Slot[Item]()
    t.value = Item("g")
    got = t.value
    assert got is not None and got.tag == "g"


# ---- the class-level descriptor ----


def test_descriptor_uses_setter_type() -> None:
    h = Host()
    a = Item("d")
    type(h).content.fset(h, a)
    assert type(h).content.fget(h) is a
    b = Item("e")
    Host.content.__set__(h, b)
    assert cast(Item, Host.content.__get__(h)) is b
    n = Named()
    type(n).name.fset(n, None)
    assert type(n).name.fget(n) == "anon"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_nullable_getter_non_nullable_setter, test_nullable_getter_non_nullable_setter.__name__)
    registry.add_test_method(test_non_nullable_getter_nullable_setter, test_non_nullable_getter_nullable_setter.__name__)
    registry.add_test_method(test_iterable_setter_and_augmented_assignment,
                             test_iterable_setter_and_augmented_assignment.__name__)
    registry.add_test_method(test_inherited_and_overridden, test_inherited_and_overridden.__name__)
    registry.add_test_method(test_generic_asymmetric, test_generic_asymmetric.__name__)
    registry.add_test_method(test_descriptor_uses_setter_type, test_descriptor_uses_setter_type.__name__)

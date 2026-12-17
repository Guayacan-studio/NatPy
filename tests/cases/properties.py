# natpy-test: kind=case expect=run
# summary: @property getters/setters/deleters, generic property descriptors, and inheritance/override interaction
# exercises: classes-inheritance.md properties, builtins.py property/Property, classes-inheritance.md properties (deleter), classes-inheritance.md properties (generic descriptor), generics.md, classes-inheritance.md properties (generic class, generic value), non-generic value), classes-inheritance.md properties (descriptor __get__ as callable), builtins.py property, classes-inheritance.md properties (getter-only), classes-inheritance.md properties (inheritance, no override), classes-inheritance.md properties (overriding), classes-inheritance.md properties (super().<property> getter), classes-inheritance.md properties (nullable-reference return type)

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable, cast


# ---- property_basic ----

class property_basic__MyClass:
    _age: int

    def __init__(self) -> None:
        self._age = 0

    @property
    def age(self) -> int:
        return self._age

    @age.setter
    def age(self, value: int) -> None:
        self._age = value


def test_property_basic() -> None:
    c = property_basic__MyClass()
    c.age = 23
    assert c.age == 23
    the_property_descriptor: property = property_basic__MyClass.age
    the_property_descriptor.__set__(c, 23)
    assert c.age == 23
    assert cast(int, the_property_descriptor.__get__(c)) == 23
    assert cast(int, property_basic__MyClass.age.__get__(c)) == 23


# ---- property_deleter ----

class property_deleter__MyClass:
    _age: int
    _cleared: bool

    def __init__(self) -> None:
        self._age = 10
        self._cleared = False

    @property
    def age(self) -> int:
        return self._age

    @age.setter
    def age(self, value: int) -> None:
        self._age = value

    @age.deleter
    def age(self) -> None:
        self._cleared = True
        self._age = 0


def test_property_deleter() -> None:
    c = property_deleter__MyClass()
    assert not c._cleared
    assert c.age == 10
    c.age = 5
    assert c.age == 5
    del c.age
    assert c._cleared
    assert c.age == 0


# ---- property_generic_descriptor ----

class A[T]:
    _v: T

    def __init__(self, v: T) -> None:
        self._v = v

    @property
    def v(self) -> T:
        return self._v

    @v.setter
    def v(self, value: T) -> None:
        self._v = value


def test_property_generic_descriptor() -> None:
    a = A[int](10)
    assert type(a).v is not None
    type(a).v.__set__(a, 5)
    assert a.v == 5
    A[int].v.__get__(a)
    assert a.v == 5


# ---- property_generic_generic ----

class property_generic_generic__Box[T]:
    _v: T

    def __init__(self, v: T) -> None:
        self._v = v

    @property
    def value(self) -> T:
        return self._v

    @value.setter
    def value(self, v: T) -> None:
        self._v = v


def test_property_generic_generic() -> None:
    b = property_generic_generic__Box[int](11)
    assert b.value == 11
    b.value = 22
    assert b.value == 22


# ---- property_generic_non_generic ----

class property_generic_non_generic__Box[T]:
    _x: int

    def __init__(self) -> None:
        self._x = 4

    @property
    def x(self) -> int:
        return self._x

    @x.setter
    def x(self, v: int) -> None:
        self._x = v


def test_property_generic_non_generic() -> None:
    b = property_generic_non_generic__Box[int]()
    assert b.x == 4
    b.x = 8
    assert b.x == 8
    box_typ: type[property_generic_non_generic__Box[int]] = property_generic_non_generic__Box[int]
    assert box_typ == property_generic_non_generic__Box[int]
    assert box_typ.__name__ == 'property_generic_non_generic__Box'
    assert box_typ.x.fget(b) == 8


# ---- property_get_callable ----

class property_get_callable__MyClass:
    _age: int

    def __init__(self) -> None:
        self._age = 21

    @property
    def age(self) -> int:
        return self._age


def apply(f: Callable[[object], object | None], x: object) -> object | None:
    return f(x)


def test_property_get_callable() -> None:
    c = property_get_callable__MyClass()
    g = property_get_callable__MyClass.age.__get__
    r = apply(g, c)
    assert cast(int, r) == 21


# ---- property_getter_only ----

class property_getter_only__MyClass:
    _n: int

    def __init__(self) -> None:
        self._n = 7

    @property
    def n(self) -> int:
        return self._n


def test_property_getter_only() -> None:
    c = property_getter_only__MyClass()
    assert c.n == 7
    assert cast(int, property_getter_only__MyClass.n.__get__(c)) == 7


# ---- property_inherit_inherit ----

class property_inherit_inherit__Base:
    _v: int

    def __init__(self) -> None:
        self._v = 9

    @property
    def val(self) -> int:
        return self._v

    @val.setter
    def val(self, v: int) -> None:
        self._v = v


class property_inherit_inherit__Sub(property_inherit_inherit__Base):
    pass


def test_property_inherit_inherit() -> None:
    s = property_inherit_inherit__Sub()
    assert s.val == 9
    s.val = 3
    assert s.val == 3
    assert s._v == 3


# ---- property_inherit_override ----

class property_inherit_override__Base:
    _v: int

    def __init__(self) -> None:
        self._v = 1

    @property
    def val(self) -> int:
        return self._v

    @val.setter
    def val(self, v: int) -> None:
        self._v = v


class property_inherit_override__Sub(property_inherit_override__Base):

    @property
    def val(self) -> int:
        return self._v * 10

    @val.setter
    def val(self, v: int) -> None:
        self._v = v + 1


def test_property_inherit_override() -> None:
    b = property_inherit_override__Base()
    assert b.val == 1
    b.val = 5
    assert b.val == 5
    s = property_inherit_override__Sub()
    assert s.val == 10
    s.val = 3
    assert s.val == 40


# ---- property_super_getter_setter ----

class property_super_getter_setter__Base:
    _v: bool

    def __init__(self) -> None:
        self._v = True

    @property
    def visible(self) -> bool:
        return self._v

    def _set_visible(self, value: bool) -> None:
        self._v = value


class property_super_getter_setter__Sub(property_super_getter_setter__Base):

    def __init__(self) -> None:
        super().__init__()

    @property
    def visible(self) -> bool:
        return super().visible

    @visible.setter
    def visible(self, value: bool) -> None:
        self._set_visible(value)


def test_property_super_getter_setter() -> None:
    s = property_super_getter_setter__Sub()
    assert s.visible
    s.visible = False
    assert not s.visible


# ---- property_nullable_return ----

class property_nullable_return__MyClass:
    _name: str | None

    def __init__(self, name: str | None) -> None:
        self._name = name

    @property
    def name(self) -> str | None:
        return self._name

    @name.setter
    def name(self, value: str | None) -> None:
        self._name = value


def test_property_nullable_return() -> None:
    c = property_nullable_return__MyClass("Ada")
    assert c.name == "Ada"
    c.name = None
    assert c.name is None
    c.name = "Grace"
    assert c.name == "Grace"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_property_basic, test_property_basic.__name__)
    registry.add_test_method(test_property_deleter, test_property_deleter.__name__)
    registry.add_test_method(test_property_generic_descriptor, test_property_generic_descriptor.__name__)
    registry.add_test_method(test_property_generic_generic, test_property_generic_generic.__name__)
    registry.add_test_method(test_property_generic_non_generic, test_property_generic_non_generic.__name__)
    registry.add_test_method(test_property_get_callable, test_property_get_callable.__name__)
    registry.add_test_method(test_property_getter_only, test_property_getter_only.__name__)
    registry.add_test_method(test_property_inherit_inherit, test_property_inherit_inherit.__name__)
    registry.add_test_method(test_property_inherit_override, test_property_inherit_override.__name__)
    registry.add_test_method(test_property_super_getter_setter, test_property_super_getter_setter.__name__)
    registry.add_test_method(test_property_nullable_return, test_property_nullable_return.__name__)

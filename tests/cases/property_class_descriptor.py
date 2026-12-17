# natpy-test: kind=case expect=run
# summary: type(c) returns the synthesized __MyClass_type class descriptor; type(c).age descriptor access
# exercises: classes-inheritance.md properties (class descriptor), builtins.py type
from __future__ import annotations
from test_registry import ITestRegistry


class MyClass:
    _age: int

    def __init__(self) -> None:
        self._age = 7

    @property
    def age(self) -> int:
        return self._age

    @age.setter
    def age(self, value: int) -> None:
        self._age = value


# Class and type-parameter names that the generated descriptor accessor must not capture.
class P:
    @property
    def size(self) -> int:
        return 1


class D:
    @property
    def size(self) -> int:
        return 2


class Pair[TP, D, P]:
    first: TP

    def __init__(self, first: TP) -> None:
        self.first = first

    @property
    def head(self) -> TP:
        return self.first


def test_descriptor_helper_names() -> None:
    assert P.size.fget(P()) == 1
    assert D.size.fget(D()) == 2
    pr = Pair[int, str, float](5)
    assert Pair[int, str, float].head.fget(pr) == 5
    assert Pair[int, str, float].head is Pair[int, str, float].head


def test_property_class_descriptor() -> None:
    c = MyClass()
    t = type(c)
    assert t.__name__ == "MyClass"
    assert MyClass.age is not None
    assert MyClass.age is MyClass.age
    assert type(c).age is MyClass.age
    MyClass.age.__set__(c, 42)
    assert c.age == 42
    assert type(c).age.__get__(c) is not None


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_property_class_descriptor, test_property_class_descriptor.__name__)
    registry.add_test_method(test_descriptor_helper_names, test_descriptor_helper_names.__name__)

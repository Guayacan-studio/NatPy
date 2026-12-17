# natpy-test: kind=case expect=run
# summary: a user class whose __init__ has union parameters or @overload signatures -- arm selection by argument type, a default that belongs to a non-first arm, a two-union constructor, a subclass delegating to the overloaded base __init__, and construction through a typed local
# exercises: 01-type-system/unions.md, 03-semantics/functions-and-calls.md §11, 01-type-system/classes-inheritance.md §4a

from __future__ import annotations

from typing import overload

from test_registry import ITestRegistry


class Tagged:
    number: int
    text: str
    kind: str

    def __init__(self, x: int | str = "dflt") -> None:
        if isinstance(x, int):
            self.number = x
            self.text = str(x)
            self.kind = "int"
        else:
            self.number = len(x)
            self.text = x
            self.kind = "str"


class IntFirst:
    value: int

    def __init__(self, x: int | str = 7) -> None:
        if isinstance(x, int):
            self.value = x
        else:
            self.value = -len(x)


class Pair:
    left: str
    right: str

    def __init__(self, a: int | str, b: int | str = 1) -> None:
        self.left = str(a)
        self.right = str(b)


class Stub:
    value: str

    @overload
    def __init__(self, x: int, y: str = ...) -> None: ...
    @overload
    def __init__(self, x: str, y: str = ...) -> None: ...
    def __init__(self, x: int | str, y: str = "") -> None:
        if isinstance(x, int):
            self.value = "n" + str(x)
        else:
            self.value = x + y


class Derived(Tagged):
    extra: int

    def __init__(self, x: int | str, extra: int) -> None:
        super().__init__(x)
        self.extra = extra


def test_union_init_default_on_later_arm() -> None:
    t = Tagged()
    assert t.kind == "str" and t.text == "dflt" and t.number == 4
    u = Tagged(5)
    assert u.kind == "int" and u.number == 5 and u.text == "5"
    v = Tagged("hello")
    assert v.kind == "str" and v.number == 5
    w = IntFirst()
    assert w.value == 7
    assert IntFirst("abc").value == -3
    assert IntFirst(2).value == 2


def test_two_union_init() -> None:
    p = Pair(1)
    assert p.left == "1" and p.right == "1"
    q = Pair("a", "b")
    assert q.left == "a" and q.right == "b"
    r = Pair("a")
    assert r.left == "a" and r.right == "1"
    s = Pair(3, "z")
    assert s.left == "3" and s.right == "z"


def test_explicit_overload_init() -> None:
    assert Stub(3).value == "n3"
    assert Stub("a", "b").value == "ab"


def test_subclass_delegating_to_overloaded_init() -> None:
    d = Derived("xy", 9)
    assert d.kind == "str" and d.number == 2 and d.extra == 9
    e = Derived(6, 1)
    assert e.kind == "int" and e.number == 6
    base: Tagged = Derived("abc", 0)
    assert base.text == "abc"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_union_init_default_on_later_arm, test_union_init_default_on_later_arm.__name__)
    registry.add_test_method(test_two_union_init, test_two_union_init.__name__)
    registry.add_test_method(test_explicit_overload_init, test_explicit_overload_init.__name__)
    registry.add_test_method(test_subclass_delegating_to_overloaded_init, test_subclass_delegating_to_overloaded_init.__name__)

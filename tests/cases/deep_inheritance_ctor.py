# natpy-test: kind=case expect=run
# summary: deep (>= 3 level) concrete inheritance where an ancestor constructor has a required parameter -- the most-derived class's generated C++ ctor must initialize every non-default-constructible virtual base, threading super().__init__ args up the chain
# exercises: classes-inheritance.md, docs/04-compiler-internals/known-gaps.md (deep-inheritance ctor forwarding)
from __future__ import annotations
from typing import cast
from test_registry import ITestRegistry


# --- 3-level required-arg chain (the gap's own example) ---
class A:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def kind(self) -> str:
        return "A"


class B(A):
    def __init__(self, name: str) -> None:
        super().__init__(name)


class C(B):
    def __init__(self, name: str) -> None:
        super().__init__(name)

    def kind(self) -> str:
        return "C"


# --- 4-level chain: required args at the root, a literal threaded mid-chain ---
class L1:
    label: str
    level: int

    def __init__(self, label: str, level: int) -> None:
        self.label = label
        self.level = level

    def describe(self) -> str:
        return self.label


class L2(L1):
    def __init__(self, label: str) -> None:
        super().__init__(label, 2)


class L3(L2):
    def __init__(self, label: str) -> None:
        super().__init__(label)


class L4(L3):
    def __init__(self, label: str) -> None:
        super().__init__(label)

    def describe(self) -> str:
        return self.label + "!"


# --- middle class adds its own field and its ctor sets it ---
class Base3:
    base_val: int

    def __init__(self, base_val: int) -> None:
        self.base_val = base_val

    def total(self) -> int:
        return self.base_val


class Mid3(Base3):
    mid_val: int

    def __init__(self, base_val: int) -> None:
        super().__init__(base_val)
        self.mid_val = base_val * 10

    def total(self) -> int:
        return self.base_val + self.mid_val


class Leaf3(Mid3):
    leaf_val: int

    def __init__(self, base_val: int) -> None:
        super().__init__(base_val)
        self.leaf_val = base_val * 100

    def total(self) -> int:
        return self.base_val + self.mid_val + self.leaf_val


def test_three_level_required_arg() -> None:
    c: C = C("hello")
    assert c.name == "hello"
    assert c.kind() == "C"

    b: B = B("world")
    assert b.name == "world"
    assert b.kind() == "A"


def test_four_level_chain() -> None:
    x: L4 = L4("deep")
    assert x.label == "deep"
    assert x.level == 2
    assert x.describe() == "deep!"

    y: L3 = L3("mid")
    assert y.label == "mid"
    assert y.level == 2
    assert y.describe() == "mid"


def test_middle_adds_field() -> None:
    leaf: Leaf3 = Leaf3(2)
    assert leaf.base_val == 2
    assert leaf.mid_val == 20
    assert leaf.leaf_val == 200
    assert leaf.total() == 222

    mid: Mid3 = Mid3(3)
    assert mid.base_val == 3
    assert mid.mid_val == 30
    assert mid.total() == 33


# --- __init__ that opens with a docstring, then super().__init__, then a
# residual body statement: the docstring must not be mistaken for "the first
# statement" when recognizing the base-ctor call, or super().__init__ mis-lowers
# to a raw `super()->__init__(...)` body statement (undeclared identifier). ---
class DocBase:
    a: int
    b: int

    def __init__(self, a: int, b: int) -> None:
        self.a = a
        self.b = b

    def _bump(self, by: int) -> None:
        self.a += by


class DocMid(DocBase):
    def __init__(self, a: int, b: int) -> None:
        super().__init__(a, b)


class DocLeaf(DocMid):
    tag: str

    def __init__(self, a: int, b: int) -> None:
        """Open with a docstring, forward two args, then run a real statement."""
        super().__init__(a, b)
        self.tag = "leaf"
        self._bump(5)


def test_docstring_before_super_init() -> None:
    leaf: DocLeaf = DocLeaf(10, 20)
    assert leaf.a == 15
    assert leaf.b == 20
    assert leaf.tag == "leaf"


# --- a mid-chain class threads a value into an `object`-typed grandparent
# ctor parameter. The grandparent is all-defaulted (not otherwise needing an
# explicit init), so its vbase initializer is emitted *only* because the chain
# forwards a real argument to it -- and that argument, an `int`, must be boxed
# to `Ref<object>` rather than passed as a raw `INT64_C` (`Ref(nullptr_t)` is
# deleted, so `0LL -> Ref<object>` is a hard C++ error). Mirrors stdlib
# `logging`'s `StreamHandler.__init__` doing `super().__init__(0)` up to
# `Handler(level: object = 0)`. ---
class ObjRoot:
    level: object

    def __init__(self, level: object = 0) -> None:
        self.level = level


class ObjMidLiteral(ObjRoot):
    tag: str

    def __init__(self, tag: str) -> None:
        super().__init__(7)  # bare int literal -> object param
        self.tag = tag


class ObjLeafLiteral(ObjMidLiteral):
    def __init__(self) -> None:
        super().__init__("lit")


class ObjMidParam(ObjRoot):
    tag: str

    def __init__(self, n: int, tag: str) -> None:
        super().__init__(n)  # int-typed parameter -> object param
        self.tag = tag


class ObjLeafParam(ObjMidParam):
    def __init__(self, n: int) -> None:
        super().__init__(n, "param")


def test_literal_threaded_into_object_vbase() -> None:
    leaf: ObjLeafLiteral = ObjLeafLiteral()
    assert leaf.tag == "lit"
    assert cast(int, leaf.level) == 7


def test_value_param_threaded_into_object_vbase() -> None:
    leaf: ObjLeafParam = ObjLeafParam(42)
    assert leaf.tag == "param"
    assert cast(int, leaf.level) == 42

    mid: ObjMidParam = ObjMidParam(9, "m")
    assert cast(int, mid.level) == 9


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_three_level_required_arg, test_three_level_required_arg.__name__)
    registry.add_test_method(test_four_level_chain, test_four_level_chain.__name__)
    registry.add_test_method(test_middle_adds_field, test_middle_adds_field.__name__)
    registry.add_test_method(test_docstring_before_super_init, test_docstring_before_super_init.__name__)
    registry.add_test_method(test_literal_threaded_into_object_vbase, test_literal_threaded_into_object_vbase.__name__)
    registry.add_test_method(test_value_param_threaded_into_object_vbase,
                             test_value_param_threaded_into_object_vbase.__name__)

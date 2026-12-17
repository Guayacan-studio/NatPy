# natpy-test: kind=case expect=run
# summary: `__del__` follows CPython on both backends -- only the most-derived `__del__` runs automatically (a base's
#   runs only through an explicit `super().__del__()`), every body sees the fully-formed dynamic type, it runs at most
#   once automatically while explicit calls are ordinary calls, an escaping exception is reported and ignored, and a
#   finalizer that resurrects the object is not run a second time
# exercises: dunder-methods.md §1, memory-model.md §4

from __future__ import annotations
from test_registry import ITestRegistry
from natpy import __emit_cpp__


def _force_collect() -> None:
    # Several cycles: an object's fields can become unreachable one collection after their owner.
    __emit_cpp__("#if !defined(NATPY_RT_NO_GC)\n    for (int i = 0; i < 4; ++i) sgcl::collector::force_collect(true);\n#endif")


# ---- only the one __del__ found by attribute lookup on the most-derived class runs ----

_chain_log: list[str] = []


class A:
    def name(self) -> str:
        return "A"

    def __del__(self) -> None:
        _chain_log.append("A.__del__ sees " + self.name())


class B(A):
    def name(self) -> str:
        return "B"

    def __del__(self) -> None:
        _chain_log.append("B.__del__ sees " + self.name())


class C(B):
    def name(self) -> str:
        return "C"


class D(C):
    def name(self) -> str:
        return "D"

    def __del__(self) -> None:
        _chain_log.append("D.__del__ sees " + self.name())


def _drop_d() -> None:
    d = D()
    assert d.name() == "D"


def test_only_most_derived_del_runs() -> None:
    _drop_d()
    _force_collect()
    assert _chain_log == ["D.__del__ sees D"]


# ---- an explicit super().__del__() chain runs every body, each seeing the dynamic type ----

_super_log: list[str] = []


class Base:
    def name(self) -> str:
        return "Base"

    def __del__(self) -> None:
        _super_log.append("Base.__del__ sees " + self.name())


class Mid(Base):
    def name(self) -> str:
        return "Mid"

    def __del__(self) -> None:
        _super_log.append("Mid.__del__ sees " + self.name())
        super().__del__()


class Leaf(Mid):
    def name(self) -> str:
        return "Leaf"

    def __del__(self) -> None:
        _super_log.append("Leaf.__del__ sees " + self.name())
        super().__del__()


def _drop_leaf() -> None:
    leaf = Leaf()
    assert leaf.name() == "Leaf"


def test_explicit_super_del_chain() -> None:
    _drop_leaf()
    _force_collect()
    assert _super_log == ["Leaf.__del__ sees Leaf", "Mid.__del__ sees Leaf", "Base.__del__ sees Leaf"]


# ---- a subclass without __del__ inherits its parent's, also through a class without one ----

_inherit_log: list[str] = []


class Parent:
    def name(self) -> str:
        return "Parent"

    def __del__(self) -> None:
        _inherit_log.append("Parent.__del__ sees " + self.name())


class Child(Parent):
    def name(self) -> str:
        return "Child"


class Grandchild(Child):
    def name(self) -> str:
        return "Grandchild"


def _drop_child_and_grandchild() -> None:
    c = Child()
    g = Grandchild()
    assert c.name() == "Child"
    assert g.name() == "Grandchild"


def test_inherited_del_runs_for_subclass_without_own() -> None:
    _drop_child_and_grandchild()
    _force_collect()
    assert len(_inherit_log) == 2
    assert "Parent.__del__ sees Child" in _inherit_log
    assert "Parent.__del__ sees Grandchild" in _inherit_log


# ---- explicit calls are ordinary calls; the automatic run happens once ----

_explicit_log: list[str] = []


class Explicit:
    def __del__(self) -> None:
        _explicit_log.append("body")


def _call_del_twice_then_drop() -> None:
    e = Explicit()
    e.__del__()
    e.__del__()
    assert len(_explicit_log) == 2


def test_explicit_del_call_runs_body_and_automatic_run_is_once() -> None:
    _call_del_twice_then_drop()
    _force_collect()
    assert _explicit_log == ["body", "body", "body"]


# ---- an exception escaping __del__ is ignored ----

_raise_log: list[str] = []


class Raiser:
    def __del__(self) -> None:
        _raise_log.append("before")
        raise ValueError("boom in __del__")


def _drop_raiser() -> None:
    r = Raiser()
    assert r is not None


def test_exception_in_del_is_ignored() -> None:
    _drop_raiser()
    _force_collect()
    _raise_log.append("continued")
    assert _raise_log == ["before", "continued"]


# ---- resurrection: the object survives and __del__ does not run again ----

_resurrect_log: list[str] = []
_survivors: list[Phoenix] = []


class Phoenix:
    def __del__(self) -> None:
        _resurrect_log.append("del")
        _survivors.append(self)


def _drop_phoenix() -> None:
    p = Phoenix()
    assert p is not None


def test_resurrected_object_is_not_finalized_twice() -> None:
    _drop_phoenix()
    _force_collect()
    assert _resurrect_log == ["del"]
    assert len(_survivors) == 1
    _survivors.clear()
    _force_collect()
    assert _resurrect_log == ["del"]


# ---- generic classes ----

_generic_log: list[str] = []


class Box[T]:
    item: T
    log: list[str]

    def __init__(self, item: T, log: list[str]) -> None:
        self.item = item
        self.log = log

    def label(self) -> str:
        return "Box"

    def __del__(self) -> None:
        self.log.append("Box.__del__ sees " + self.label())


class IntBox(Box[int]):
    def label(self) -> str:
        return "IntBox"

    def __del__(self) -> None:
        self.log.append("IntBox.__del__ sees " + self.label() + " " + str(self.item))
        super().__del__()


def _drop_boxes() -> None:
    plain = Box("s", _generic_log)
    derived = IntBox(7, _generic_log)
    assert plain.item == "s"
    assert derived.item == 7


def test_generic_class_del() -> None:
    _drop_boxes()
    _force_collect()
    assert len(_generic_log) == 3
    assert "Box.__del__ sees Box" in _generic_log
    assert "IntBox.__del__ sees IntBox 7" in _generic_log
    assert "Box.__del__ sees IntBox" in _generic_log


# ---- fields (value and reference typed) of an intact graph are readable from __del__ ----

_fields_log: list[str] = []


class Leafy:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        _fields_log.append("leafy:" + self.tag)


class Holder:
    count: int
    ratio: float
    leafy: Leafy
    tags: list[str]

    def __init__(self, leafy: Leafy) -> None:
        self.count = 3
        self.ratio = 0.5
        self.leafy = leafy
        self.tags = ["x", "y"]

    def __del__(self) -> None:
        _fields_log.append("holder:" + str(self.count) + ":" + str(self.ratio) + ":" + self.leafy.tag + ":" + self.tags[1])


class SubHolder(Holder):
    def __del__(self) -> None:
        _fields_log.append("sub:" + self.leafy.tag)
        super().__del__()


def _drop_holders() -> None:
    h = SubHolder(Leafy("q"))
    assert h.count == 3


def test_del_reads_value_and_reference_fields() -> None:
    _drop_holders()
    _force_collect()
    assert "sub:q" in _fields_log
    assert "holder:3:0.5:q:y" in _fields_log
    assert "leafy:q" in _fields_log
    assert len(_fields_log) == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_only_most_derived_del_runs, test_only_most_derived_del_runs.__name__)
    registry.add_test_method(test_explicit_super_del_chain, test_explicit_super_del_chain.__name__)
    registry.add_test_method(
        test_inherited_del_runs_for_subclass_without_own, test_inherited_del_runs_for_subclass_without_own.__name__
    )
    registry.add_test_method(
        test_explicit_del_call_runs_body_and_automatic_run_is_once,
        test_explicit_del_call_runs_body_and_automatic_run_is_once.__name__,
    )
    registry.add_test_method(test_exception_in_del_is_ignored, test_exception_in_del_is_ignored.__name__)
    registry.add_test_method(
        test_resurrected_object_is_not_finalized_twice, test_resurrected_object_is_not_finalized_twice.__name__
    )
    registry.add_test_method(test_generic_class_del, test_generic_class_del.__name__)
    registry.add_test_method(test_del_reads_value_and_reference_fields, test_del_reads_value_and_reference_fields.__name__)

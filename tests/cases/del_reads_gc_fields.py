# natpy-test: kind=case expect=run
# summary: __del__ reads reference-typed fields (incl. ones whose own class has __del__), also when inherited by a
#   subclass -- SGCL used to null a dead object's GC-pointer fields before its destructor ran, under both backends
# exercises: dunder-methods.md §1

from __future__ import annotations
from test_registry import ITestRegistry
from natpy import __emit_cpp__


_log: list[str] = []


class Inner:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def __del__(self) -> None:
        _log.append("inner:" + self.name)


class Outer:
    inner: Inner
    others: list[Inner]

    def __init__(self, inner: Inner) -> None:
        self.inner = inner
        self.others = [Inner("other")]

    def __del__(self) -> None:
        _log.append("outer:" + self.inner.name + ":" + self.others[0].name)


class Derived(Outer):
    tag: str

    def __init__(self, inner: Inner) -> None:
        super().__init__(inner)
        self.tag = "d"


def _force_collect() -> None:
    # Several cycles: the list's elements can become unreachable one collection after their owner's fields.
    __emit_cpp__("#if !defined(NATPY_RT_NO_GC)\n    for (int i = 0; i < 4; ++i) sgcl::collector::force_collect(true);\n#endif")


def make_graph() -> None:
    o = Outer(Inner("a"))
    assert o.inner.name == "a"
    d = Derived(Inner("b"))
    assert d.tag == "d"


def test_del_reads_fields_of_dead_graph() -> None:
    make_graph()
    _force_collect()
    assert "outer:a:other" in _log
    assert "outer:b:other" in _log
    assert "inner:a" in _log
    assert "inner:b" in _log
    assert _log.count("inner:other") == 2
    assert len(_log) == 6


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_del_reads_fields_of_dead_graph, test_del_reads_fields_of_dead_graph.__name__)

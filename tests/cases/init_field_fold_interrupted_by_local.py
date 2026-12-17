# natpy-test: kind=case expect=run
# summary: a local variable declaration (or any other non-`self.field = expr` statement) interleaved among `__init__`'s field assignments must not drop the fields assigned after it from the C++ constructor's member-initializer list -- emit_constructor's field-init fold now walks the whole body, not just a leading contiguous run
# exercises: classes-inheritance.md (constructor codegen), docs/99-codegen-reference/mapping-tables.md
from __future__ import annotations
from test_registry import ITestRegistry


# --- interruption at the very top of __init__ ---
class Foo:
    b: str
    c: set[int]

    def __init__(self, name: str = "") -> None:
        local_var: int = 5
        self.b = name
        self.c = set()
        self.c.add(local_var)


# --- interruption between two field assignments, with a later field whose
# init expression doesn't reference the local (so it can still be safely
# folded), plus a body statement after the fold that reads the already-
# folded field ---
class Bar:
    a: str
    b: set[int]
    c: str

    def __init__(self, name: str = "") -> None:
        self.a = name
        local_var: int = 5
        self.b = set()
        self.b.add(local_var)
        self.c = name + "!"


# --- full leading-run fold across a super().__init__ chain, with a nested
# custom-class field, still works unchanged (no interruption at all) ---
class Inner:
    label: str

    def __init__(self, label: str) -> None:
        self.label = label


class Base:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


class Derived(Base):
    inner: Inner
    tag: str

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.inner = Inner(name)
        self.tag = name + "-d"


def test_interruption_at_top() -> None:
    f: Foo = Foo("hi")
    assert f.b == "hi"
    assert len(f.c) == 1
    assert 5 in f.c


def test_interruption_in_middle() -> None:
    b: Bar = Bar("hi")
    assert b.a == "hi"
    assert len(b.b) == 1
    assert 5 in b.b
    assert b.c == "hi!"


def test_full_fold_regression() -> None:
    d: Derived = Derived("x")
    assert d.name == "x"
    assert d.tag == "x-d"
    assert d.inner.label == "x"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_interruption_at_top, test_interruption_at_top.__name__)
    registry.add_test_method(test_interruption_in_middle, test_interruption_in_middle.__name__)
    registry.add_test_method(test_full_fold_regression, test_full_fold_regression.__name__)

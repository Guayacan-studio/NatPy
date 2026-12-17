# natpy-test: kind=case expect=run
# summary: `super().__init__(...)` may appear anywhere in `__init__`. `__init__` is a plain
#   non-virtual method and the call lowers to an ordinary qualified `Base::__init__(...)`
#   emitted in place (classes-inheritance.md §4a), so it may sit in one arm of an if/else,
#   inside a loop, run twice, follow a statement that runs code, or follow a local binding.
#   A root class's own `super().__init__()` reaches `object.__init__` and is dropped.
#   `Base.__init__` reads a field the derived class assigned before calling it, which only
#   holds if the base call really runs where it is written. Also covers a method call from a
#   base `__init__` reaching the subclass's override: the object is whole before any `__init__`
#   runs, so `self` is the subclass from the first line, as in CPython.
# exercises: docs/01-type-system/classes-inheritance.md §4a
from __future__ import annotations
from test_registry import ITestRegistry


def audit(tag: str) -> str:
    return tag + "!"


class Base:
    tag: str
    seen: int

    def __init__(self, tag: str) -> None:
        self.tag = tag
        self.seen = self.seen + 1


class Root:
    n: int

    def __init__(self, n: int) -> None:
        super().__init__()
        self.n = n


class Branched(Base):
    size: int

    def __init__(self, size: int) -> None:
        self.seen = 0
        if size > 0:
            super().__init__("big")
        else:
            super().__init__("small")
        self.size = size


class AfterStatement(Base):
    size: int

    def __init__(self, size: int) -> None:
        self.seen = 0
        label: str = audit("derived")
        super().__init__(label)
        self.size = size


class Twice(Base):
    size: int

    def __init__(self, size: int) -> None:
        self.seen = 0
        super().__init__("first")
        super().__init__("second")
        self.size = size


class InLoop(Base):
    size: int

    def __init__(self, size: int) -> None:
        self.seen = 0
        for i in range(size):
            super().__init__("round" + str(i))
        self.size = size


def test_super_init_in_branch() -> None:
    big: Branched = Branched(3)
    assert big.tag == "big"
    assert big.size == 3
    assert big.seen == 1

    small: Branched = Branched(-1)
    assert small.tag == "small"
    assert small.size == -1
    assert small.seen == 1


def test_super_init_after_statement() -> None:
    d: AfterStatement = AfterStatement(2)
    assert d.tag == "derived!"
    assert d.size == 2
    assert d.seen == 1


def test_super_init_called_twice() -> None:
    d: Twice = Twice(5)
    assert d.tag == "second"
    assert d.size == 5
    assert d.seen == 2


def test_super_init_in_loop() -> None:
    d: InLoop = InLoop(3)
    assert d.tag == "round2"
    assert d.size == 3
    assert d.seen == 3

    none: InLoop = InLoop(0)
    assert none.size == 0
    assert none.seen == 0


def test_root_class_super_init_is_dropped() -> None:
    r: Root = Root(7)
    assert r.n == 7


class Described:
    label: str

    def __init__(self) -> None:
        self.label = self.describe()

    def describe(self) -> str:
        return "base"


class DescribedSub(Described):
    def describe(self) -> str:
        return "derived"


def test_method_call_from_base_init_reaches_override() -> None:
    b: Described = Described()
    assert b.label == "base"

    d: DescribedSub = DescribedSub()
    assert d.label == "derived"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_super_init_in_branch, test_super_init_in_branch.__name__)
    registry.add_test_method(test_super_init_after_statement, test_super_init_after_statement.__name__)
    registry.add_test_method(test_super_init_called_twice, test_super_init_called_twice.__name__)
    registry.add_test_method(test_super_init_in_loop, test_super_init_in_loop.__name__)
    registry.add_test_method(test_root_class_super_init_is_dropped, test_root_class_super_init_is_dropped.__name__)
    registry.add_test_method(test_method_call_from_base_init_reaches_override,
                             test_method_call_from_base_init_reaches_override.__name__)

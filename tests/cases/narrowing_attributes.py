# natpy-test: kind=case expect=run
# summary: control-flow narrowing of attribute chains (`self.x`, `a.b.c`, a property read) --
#   isinstance() and `is not None` on a field, narrowed reads observing a field the guarded code
#   itself rewrites (directly and through a call), a narrowed `Callable | None` field invoked, and
#   comparing a narrowed nullable field/property against `self`
# exercises: 01-type-system/nullability.md §4
from __future__ import annotations
from typing import Callable
from test_registry import ITestRegistry


class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


class Base:
    _parent: Base | None

    def __init__(self) -> None:
        self._parent = None

    @property
    def parent(self) -> Base | None:
        return self._parent

    def release(self, child: Base) -> None:
        pass


class Node(Base):
    sleepers: int
    box: Box | None
    count: int | None
    moved: int
    on_change: Callable[[int], int] | None

    def __init__(self) -> None:
        super().__init__()
        self.sleepers = 0
        self.box = Box(1)
        self.count = 1
        self.moved = 0
        self.on_change = None

    def sleep(self) -> None:
        # isinstance() on a nullable field narrows away None and the base class at once.
        if isinstance(self._parent, Node):
            parent: Node = self._parent
            parent.sleepers += 1

    def parent_depth(self) -> int:
        # ...and a second read of the same chain stays narrowed.
        if isinstance(self._parent, Node):
            return self._parent.sleepers + 1

        return 0

    def replace_box(self) -> int:
        # A narrowed read loads the field where it stands: this one must see the new box.
        if self.box is not None:
            self.box = Box(9)
            return self.box.v

        return 0

    def bump(self) -> None:
        self.box = Box(6)
        self.count = 6

    def box_after_call(self) -> int:
        # Same, across a call that rewrites the field.
        if self.box is not None:
            self.bump()
            return self.box.v

        return 0

    def count_or_zero(self) -> int:
        return self.count if self.count is not None else 0

    def count_after_write(self) -> int:
        if self.count is not None:
            self.count = self.count + 1
            return self.count

        return -1

    def notify(self, value: int) -> int:
        # A `Callable[...] | None` field is called through its own narrowing.
        if self.on_change is not None:
            return self.on_change(value)

        return value

    def adopt(self, child: Node) -> None:
        # A nullable property compared against `self`.
        if child.parent and child.parent != self:
            child.parent.release(child)

        child._parent = self

    def release(self, child: Base) -> None:
        self.moved += 1

    def is_own_parent(self) -> bool:
        if self._parent is None:
            return False

        return self._parent is self


class Chain:
    inner: Node | None

    def __init__(self, inner: Node | None) -> None:
        self.inner = inner


def chain_depth(c: Chain) -> int:
    # A two-level chain: the outer read narrows, the inner one narrows on top of it.
    if c.inner is not None and c.inner.box is not None:
        return c.inner.box.v

    return -1


def local_callable(hook: Callable[[int], int] | None, value: int) -> int:
    if hook is None:
        return value

    return hook(value)


def test_isinstance_on_field() -> None:
    root = Node()
    child = Node()
    child._parent = root
    child.sleep()
    assert root.sleepers == 1
    assert child.parent_depth() == 2
    Node().sleep()
    assert Node().parent_depth() == 0


def test_narrowed_read_is_live() -> None:
    assert Node().replace_box() == 9
    assert Node().box_after_call() == 6
    assert Node().count_or_zero() == 1
    n = Node()
    n.count = None
    assert n.count_or_zero() == 0
    assert Node().count_after_write() == 2


def test_callable_field_and_local() -> None:
    n = Node()
    assert n.notify(3) == 3
    n.on_change = lambda x: x * 2
    assert n.notify(3) == 6
    assert local_callable(None, 4) == 4
    assert local_callable(lambda x: x + 1, 4) == 5


def test_self_comparison_and_chains() -> None:
    a = Node()
    b = Node()
    c = Node()
    a.adopt(c)
    a.adopt(c)
    b.adopt(c)
    assert a.moved == 1
    assert b.moved == 0
    assert not a.is_own_parent()
    a._parent = a
    assert a.is_own_parent()
    assert chain_depth(Chain(Node())) == 1
    assert chain_depth(Chain(None)) == -1
    empty = Node()
    empty.box = None
    assert chain_depth(Chain(empty)) == -1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_isinstance_on_field, test_isinstance_on_field.__name__)
    registry.add_test_method(test_narrowed_read_is_live, test_narrowed_read_is_live.__name__)
    registry.add_test_method(test_callable_field_and_local, test_callable_field_and_local.__name__)
    registry.add_test_method(test_self_comparison_and_chains, test_self_comparison_and_chains.__name__)

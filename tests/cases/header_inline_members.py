# natpy-test: kind=case expect=run
# summary: @__inline__ members are defined in the generated header (inline definition after every declaration) -- free functions, @value_type and reference-class methods, property getters/setters, static/class methods, an __init__, dunders, defaults and keyword-only parameters, overrides, bodies that use later-declared module members and module variables; raw __emit_cpp__ glue in an inline body
# exercises: 04-compiler-internals/cpp-glue.md

from __future__ import annotations

from dataclasses import dataclass

from natpy import __cpp_include__, __emit_cpp__, __inline__, __noexcept__, value_type
from test_registry import ITestRegistry

__cpp_include__('<cstdint>', cpp_only=False)

hi_calls: int = 0


@__inline__
def hi_first(x: int) -> int:
    return hi_second(x) + 1


def hi_second(x: int) -> int:
    global hi_calls
    hi_calls += 1
    return x * 2


@__inline__
def hi_defaults(a: int, b: int = 10, *, scale: int = 1) -> int:
    return (a + b) * scale


@__inline__
@__noexcept__
def hi_glue(x: int) -> int:
    __emit_cpp__('// glue statement inside an inline body')
    return x + 3


@__inline__
def hi_later_class(v: int) -> int:
    return HiLater(v).twice()


@__inline__
def hi_shared_default(item: int, bag: list[int] = []) -> int:
    bag.append(item)
    return len(bag)


@__inline__
def hi_closure(n: int) -> int:
    add = lambda k: k + n
    return add(1) + add(2)


@value_type
@dataclass(frozen=True)
class HiPoint:
    x: int
    y: int

    @__inline__
    def total(self) -> int:
        return self.x + self.y

    @__inline__
    @property
    def swapped(self) -> HiPoint:
        return HiPoint(self.y, self.x)

    @__inline__
    def scaled(self, k: int, *, offset: int = 0) -> HiPoint:
        return HiPoint(self.x * k + offset, self.y * k + offset)

    @__inline__
    def __add__(self, other: HiPoint) -> HiPoint:
        return HiPoint(self.x + other.x, self.y + other.y)

    @__inline__
    @staticmethod
    def origin() -> HiPoint:
        return HiPoint(0, 0)


class HiBase:
    base_calls: int

    def __init__(self) -> None:
        self.base_calls = 0

    def describe(self) -> int:
        return 1


class HiCounter(HiBase):
    count: int

    @__inline__
    def __init__(self, start: int) -> None:
        super().__init__()
        self.count = start

    @__inline__
    def bump(self, by: int = 1) -> int:
        self.count += by
        return self.count

    @__inline__
    @property
    def doubled(self) -> int:
        return self.count * 2

    @__inline__
    @doubled.setter
    def doubled(self, value: int) -> None:
        self.count = value // 2

    @__inline__
    def describe(self) -> int:
        return self.count + HiBase.describe(self)

    @__inline__
    @staticmethod
    def make(n: int) -> HiCounter:
        return HiCounter(n)

    @__inline__
    @classmethod
    def zero(cls) -> HiCounter:
        return HiCounter(0)

    @__inline__
    def __len__(self) -> int:
        return self.count

    @__inline__
    def uses_module(self) -> int:
        return hi_first(self.count)


class HiLater:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def twice(self) -> int:
        return self.v * 2


def test_header_inline_functions() -> None:
    before = hi_calls
    assert hi_first(4) == 9
    assert hi_calls == before + 1
    assert hi_defaults(1) == 11
    assert hi_defaults(1, 2) == 3
    assert hi_defaults(1, 2, scale=5) == 15
    assert hi_glue(4) == 7
    assert hi_later_class(21) == 42
    assert hi_closure(10) == 23
    # a hoisted mutable default is one object per process, however many images compile the inline body
    assert hi_shared_default(1) == 1
    assert hi_shared_default(2) == 2
    assert hi_shared_default(3, []) == 1
    assert hi_shared_default(4) == 3


def test_header_inline_value_type() -> None:
    p = HiPoint(3, 4)
    assert p.total() == 7
    assert p.swapped == HiPoint(4, 3)
    assert p.scaled(2) == HiPoint(6, 8)
    assert p.scaled(2, offset=1) == HiPoint(7, 9)
    assert p + HiPoint(1, 1) == HiPoint(4, 5)
    assert HiPoint.origin() == HiPoint(0, 0)


def test_header_inline_reference_class() -> None:
    c = HiCounter(5)
    assert c.bump() == 6
    assert c.bump(4) == 10
    assert c.doubled == 20
    c.doubled = 8
    assert c.count == 4
    assert c.describe() == 5
    base: HiBase = c
    assert base.describe() == 5
    assert HiCounter.make(3).count == 3
    assert HiCounter.zero().count == 0
    assert len(c) == 4
    assert c.uses_module() == 9


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_header_inline_functions, test_header_inline_functions.__name__)
    registry.add_test_method(test_header_inline_value_type, test_header_inline_value_type.__name__)
    registry.add_test_method(test_header_inline_reference_class, test_header_inline_reference_class.__name__)

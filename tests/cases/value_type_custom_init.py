# natpy-test: kind=case expect=run
# summary: @dataclass(init=False) on a @value_type class lets the class declare
#   its own CPython-shaped `def __init__(self, ...)` -- positional + keyword
#   params with native defaults -- which becomes the flat C++ struct's
#   constructor. The mechanical field constructor is suppressed; the user body
#   assigns every stored field. Cython could not give a value type an
#   arbitrary constructor; NatPy can.
# note: `frozen=True` is deliberately omitted here. Under NatPy `@value_type`
#   already makes the struct immutable (no setters are emitted); under CPython
#   a *frozen* dataclass whose hand-written __init__ does `self.x = ...` raises
#   FrozenInstanceError (it would need `object.__setattr__`), which would break
#   the differential oracle. The stdlib datetime value types keep `frozen=True`
#   and are covered by their own native-only fixture.
# exercises: 01-type-system/value-vs-reference.md §2a; 01-type-system/
#   classes-inheritance.md §5

from __future__ import annotations

from dataclasses import dataclass, field
from natpy import value_type

from test_registry import ITestRegistry


# ---- Duration: one stored field, ctor computes it from 3 components ----
@value_type
@dataclass(init=False)
class Duration:
    ms: int

    def __init__(self, hours: int = 0, minutes: int = 0, seconds: int = 0) -> None:
        self.ms = ((hours * 60 + minutes) * 60 + seconds) * 1000

    def as_seconds(self) -> int:
        return self.ms // 1000


def test_duration_all_defaults() -> None:
    d: Duration = Duration()
    assert d.ms == 0


def test_duration_positional() -> None:
    d: Duration = Duration(1, 2, 3)
    assert d.ms == 3723 * 1000
    assert d.as_seconds() == 3723


def test_duration_keyword_out_of_order() -> None:
    d: Duration = Duration(seconds=30, hours=1)
    assert d.ms == 3630 * 1000


def test_duration_partial_positional() -> None:
    d: Duration = Duration(2)
    assert d.ms == 7200 * 1000


# ---- Vec2: two stored fields, ctor assigns both directly ----
@value_type
@dataclass(init=False)
class Vec2:
    x: float
    y: float

    def __init__(self, x: float = 0.0, y: float = 0.0) -> None:
        self.x = x
        self.y = y

    def norm_sq(self) -> float:
        return self.x * self.x + self.y * self.y


def test_vec2_construct_and_method() -> None:
    v: Vec2 = Vec2(3.0, 4.0)
    assert v.norm_sq() == 25.0


def test_vec2_default() -> None:
    v: Vec2 = Vec2()
    assert v.norm_sq() == 0.0


# ---- Temperature: validation (ValueError) inside __init__ ----
@value_type
@dataclass(init=False)
class Temperature:
    millikelvin: int

    def __init__(self, celsius: float) -> None:
        mk: int = round((celsius + 273.15) * 1000)
        if mk < 0:
            raise ValueError("below absolute zero")
        self.millikelvin = mk


def test_temperature_ok() -> None:
    t: Temperature = Temperature(0.0)
    assert t.millikelvin == 273150


def test_temperature_rejects_below_absolute_zero() -> None:
    raised: bool = False
    try:
        Temperature(-500.0)
    except ValueError:
        raised = True
    assert raised


# ---- auto-derived eq still comes from the field list ----
def test_structural_equality_still_generated() -> None:
    a: Vec2 = Vec2(1.0, 2.0)
    b: Vec2 = Vec2(1.0, 2.0)
    c: Vec2 = Vec2(1.0, 9.0)
    assert a == b
    assert a != c


# ---- super().__init__: the base's own initializer when it comes first, a store into the base anywhere else ----
@value_type
@dataclass
class Base:
    a: int
    b: float = 2.5
    c: int | None = None
    d: str = "d"
    e: list[int] = field(default_factory=list)
    o: object = 1


@value_type
class SuperFirst(Base):
    n: int
    t: list[int]

    def __init__(self, a: int) -> None:
        """A docstring ahead of it changes nothing."""
        super().__init__(a, c=None, d="x", o=a)
        self.t = [i * a for i in range(3)]
        self.n = (k := len(self.t)) + 1
        self.n += k + sum(self.t)


@value_type
class SuperLate(Base):
    n: int
    k: int

    def __init__(self, a: int, *, k: int = 4, q: int) -> None:
        self.n = a
        twice = q * 2
        super().__init__((w := twice + 1), 3.5, w)
        self.k = k + w


@value_type
class SuperInBranch(Base):
    def __init__(self, a: int) -> None:
        if a > 2:
            super().__init__(a, d="big")
        else:
            super().__init__(0)


def noted(x: int, seen: list[int]) -> int:
    seen.append(x)
    return x


@value_type
class SuperInOrder(Base):
    def __init__(self, seen: list[int]) -> None:
        super().__init__(noted(1, seen), float(noted(2, seen)), noted(3, seen))


@value_type
class NoSuper(Base):
    def __init__(self, a: int) -> None:
        self.a = a
        self.b = 1.5
        self.c = 4
        self.d = "z"
        self.e = [1]
        self.o = "o"


def test_super_init() -> None:
    s = SuperFirst(4)
    assert (s.a, s.b, s.c, s.d, s.e, s.o) == (4, 2.5, None, "x", [], 4)
    assert (s.n, s.t) == (19, [0, 4, 8])
    t = SuperLate(1, q=7)
    assert (t.a, t.b, t.c, t.n, t.k) == (15, 3.5, 15, 1, 19)
    assert SuperInBranch(3).d == "big" and SuperInBranch(1).a == 0
    seen: list[int] = []
    v = SuperInOrder(seen)
    assert seen == [1, 2, 3] and (v.a, v.b, v.c) == (1, 2.0, 3)
    u = NoSuper(9)
    assert (u.a, u.b, u.c, u.d, u.e, u.o) == (9, 1.5, 4, "z", [1], "o")


# ---- keyword-only parameters, read by the fields' own initializers ----
@value_type
class Options:
    x: float
    y: int
    z: tuple[int, str] | None
    names: list[str]

    def __init__(self, x: int = 1, *, y: int | None = None, names: list[str] = [], extra: int = 3) -> None:
        self.x = x + extra + 0.5
        self.y = y or extra
        self.z = (x, "q") if y is None else None
        self.names = names


def test_keyword_only_parameters() -> None:
    p = Options(4, extra=5)
    assert (p.x, p.y, p.z) == (9.5, 5, (4, "q"))
    q = Options(y=8)
    assert (q.x, q.y, q.z) == (4.5, 8, None)
    p.names.append("a")
    assert Options().names == ["a"]


# ---- one constructor per signature of a union parameter ----
@value_type
class Label:
    text: str

    def __init__(self, value: int | str) -> None:
        self.text = str(value)


def test_union_parameter() -> None:
    assert Label(3).text == "3" and Label("x").text == "x"


# ---- a generic value type's own constructor ----
@value_type
@dataclass
class Cell[T]:
    v: T
    xs: list[T]
    w: T | None = None


@value_type
class Counted[T](Cell[T]):
    n: int
    ys: list[T]
    z: T | None

    def __init__(self, v: T, ys: list[T] = [], *, n: int = 3, extra: list[T] = []) -> None:
        super().__init__(v, [v])
        self.n = n
        ys.append(v)
        self.ys = ys
        self.z = None
        extra.append(v)
        self.n += len(extra)


@value_type
class Sized[T]:
    v: T
    n: int

    def __init__(self, v: T, n: int | str) -> None:
        self.v = v
        self.n = n if isinstance(n, int) else len(n)


def test_generic() -> None:
    g = Counted[str]("a")
    assert (g.v, g.xs, g.w, g.n, g.ys, g.z) == ("a", ["a"], None, 4, ["a"], None)
    h = Counted[str]("b", ["q"], n=4)
    assert (h.n, h.ys) == (6, ["q", "b"])
    assert Counted[str]("c").ys == ["a", "c"]
    assert Sized[int](3, 4).n == 4 and Sized[int](3, "abc").n == 3


# ---- __del__ is the struct's destructor; how many copies of a value it runs for is unspecified ----
dropped: list[int] = []


@value_type
class Guard:
    a: int

    def __init__(self, a: int) -> None:
        self.a = a

    def __del__(self) -> None:
        dropped.append(self.a)


@value_type
class GenericGuard[T]:
    a: T
    n: int

    def __init__(self, a: T) -> None:
        self.a = a
        self.n = 1

    def __del__(self) -> None:
        dropped.append(self.n)


def test_destructor() -> None:
    assert Guard(3).a == 3 and GenericGuard[str]("x").n == 1


@value_type
class Offset:
    x: int

    def __init__(self, x: int, by: int = 3) -> None:
        self.x = x + by


@value_type
class Doubling(Offset):
    def twice(self) -> int:
        return self.x * 2


def test_inherited_init() -> None:
    assert Doubling(1).twice() == 8
    assert Doubling(1, by=5).x == 6


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_duration_all_defaults, test_duration_all_defaults.__name__)
    registry.add_test_method(test_duration_positional, test_duration_positional.__name__)
    registry.add_test_method(test_duration_keyword_out_of_order, test_duration_keyword_out_of_order.__name__)
    registry.add_test_method(test_duration_partial_positional, test_duration_partial_positional.__name__)
    registry.add_test_method(test_vec2_construct_and_method, test_vec2_construct_and_method.__name__)
    registry.add_test_method(test_vec2_default, test_vec2_default.__name__)
    registry.add_test_method(test_temperature_ok, test_temperature_ok.__name__)
    registry.add_test_method(test_temperature_rejects_below_absolute_zero,
                              test_temperature_rejects_below_absolute_zero.__name__)
    registry.add_test_method(test_structural_equality_still_generated,
                              test_structural_equality_still_generated.__name__)
    registry.add_test_method(test_super_init, test_super_init.__name__)
    registry.add_test_method(test_keyword_only_parameters, test_keyword_only_parameters.__name__)
    registry.add_test_method(test_union_parameter, test_union_parameter.__name__)
    registry.add_test_method(test_generic, test_generic.__name__)
    registry.add_test_method(test_destructor, test_destructor.__name__)
    registry.add_test_method(test_inherited_init, test_inherited_init.__name__)

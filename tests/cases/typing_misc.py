# natpy-test: kind=case expect=run
# summary: PEP 695 type aliases, type-as-value, typing.Final, type inference, and comprehensions
# exercises: control-flow.md, value-vs-reference.md, nullability.md, builtins.py type, classes-inheritance.md class descriptors, collections.md, 01-type-system/classes-inheritance.md (typing.final), modules.md §8, classes-inheritance.md §5a-i, control-flow.md §4

from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type
from test_registry import ITestRegistry
from typing import final, Final


# ---- type_alias ----

type IntList = list[int]


type IntPair = tuple[int, int]


type MaybeInt = int | None


type AlsoIntList = IntList


def total(xs: IntList) -> int:
    result: int = 0
    for x in xs:
        result += x
    return result


nums: IntList = [1, 2, 3, 4]


def describe(n: MaybeInt) -> str:
    if n is not None:
        return 'value'
    return 'none'


type Pair[T] = tuple[T, T]


type Triple[T] = tuple[T, T, T]


def make_pair(x: int, y: int) -> Pair[int]:
    return (x, y)


def test_type_alias() -> None:
    assert total(nums) == 10
    more_nums: AlsoIntList = [5, 6]
    assert total(more_nums) == 11
    assert describe(5) == 'value'
    assert describe(None) == 'none'
    m: MaybeInt = None
    assert m is None
    m = 42
    assert m == 42
    p: Pair[int] = make_pair(10, 20)
    assert p == (10, 20)
    t: Triple[str] = ('a', 'b', 'c')
    assert t == ('a', 'b', 'c')


# ---- type_as_value ----

class type_as_value__Point:
    x: int
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y


class Tag:
    pass


class Square:
    side: int

    def __init__(self, side: int) -> None:
        self.side = side

    @property
    def area(self) -> int:
        return self.side * self.side


class TypeValueBase:

    @property
    def label(self) -> str:
        return 'base'


class TypeValueDerived(TypeValueBase):
    pass


def test_type_as_value() -> None:
    p1 = type_as_value__Point(1, 2)
    p2 = type_as_value__Point(3, 4)
    assert p1.__class__ == type_as_value__Point
    assert type(p1) == type_as_value__Point
    assert type(p1) == type(p2)
    assert p1.__class__.__name__ == 'type_as_value__Point'
    assert type(p1).__name__ == 'type_as_value__Point'
    assert type(p2).__module__ == p1.__module__
    sq = Square(5)
    assert sq.__class__ == Square
    assert type(sq).__name__ == 'Square'
    assert Square.__name__ == 'Square'
    assert type(sq).__module__ == type(sq).__module__
    assert type_as_value__Point == type_as_value__Point
    assert Tag == Tag
    assert type_as_value__Point != Tag
    assert type_as_value__Point.__name__ == 'type_as_value__Point'
    assert Tag.__name__ == 'Tag'
    assert type(p1) == type(type_as_value__Point(9, 9))
    t = type_as_value__Point
    assert t == type_as_value__Point
    assert t.__name__ == 'type_as_value__Point'
    u: type = type_as_value__Point
    assert u == type_as_value__Point
    assert type_as_value__Point.__module__ == u.__module__
    sq_typ: type[Square] = Square
    assert sq_typ == Square
    assert sq_typ.__name__ == 'Square'
    assert sq_typ.area.fget(Square(6)) == 36
    base_typ: type[TypeValueBase] = TypeValueBase
    assert base_typ.label.fget(TypeValueBase()) == 'base'
    base_typ = TypeValueDerived
    assert base_typ == TypeValueDerived
    assert base_typ.__name__ == 'TypeValueDerived'
    assert base_typ.label.fget(TypeValueDerived()) == 'base'


# ---- isinstance_dynamic_target ----
# Regression: isinstance(x, y) where `y` is a runtime `type`/`type[T]` value
# (a parameter/local a caller passed in), not a literal class name -- the
# compiler used to lower this by re-deriving `y`'s *variable name* as if it
# were a literal C++ class name (nonsense, doesn't compile). Now it emits a
# genuine runtime type-descriptor check instead.

class isinstance_dynamic_target__Base:
    pass


class isinstance_dynamic_target__Derived(isinstance_dynamic_target__Base):
    x: int

    def __init__(self) -> None:
        self.x = 1


def isinstance_dynamic_target__check(item: isinstance_dynamic_target__Base, item_type: type) -> bool:
    return isinstance(item, item_type)


def isinstance_dynamic_target__check_generic[T](
    item: isinstance_dynamic_target__Base, item_type: type[T]
) -> bool:
    return isinstance(item, item_type)


def isinstance_dynamic_target__check_bounded[T: isinstance_dynamic_target__Base](
    item: isinstance_dynamic_target__Base, item_type: type[T]
) -> bool:
    return isinstance(item, item_type)


def test_isinstance_dynamic_target() -> None:
    d = isinstance_dynamic_target__Derived()
    b = isinstance_dynamic_target__Base()
    assert isinstance_dynamic_target__check(d, isinstance_dynamic_target__Derived)
    assert not isinstance_dynamic_target__check(b, isinstance_dynamic_target__Derived)
    assert isinstance_dynamic_target__check(d, isinstance_dynamic_target__Base)
    assert isinstance_dynamic_target__check(b, isinstance_dynamic_target__Base)
    typ: type = isinstance_dynamic_target__Derived
    assert isinstance_dynamic_target__check(d, typ)
    assert not isinstance_dynamic_target__check(b, typ)
    assert isinstance_dynamic_target__check_generic(d, isinstance_dynamic_target__Derived)
    assert not isinstance_dynamic_target__check_generic(b, isinstance_dynamic_target__Derived)
    assert isinstance_dynamic_target__check_generic(d, isinstance_dynamic_target__Base)
    assert isinstance_dynamic_target__check_bounded(d, isinstance_dynamic_target__Derived)
    assert not isinstance_dynamic_target__check_bounded(b, isinstance_dynamic_target__Derived)
    assert isinstance_dynamic_target__check_bounded(b, isinstance_dynamic_target__Base)


# ---- type_builtin_class ----

l: list[int] = [1, 2, 3]


class type_builtin_class__Point:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x


def test_type_builtin_class() -> None:
    s = 'test'
    d: dict[str, int] = {'a': 1}
    ss: set[int] = {1, 2, 3}
    by = b'abc'
    assert l.__class__ == type(l)
    assert s.__class__ == type(s)
    assert d.__class__ == type(d)
    assert ss.__class__ == type(ss)
    assert by.__class__ == type(by)
    assert s.__class__.__module__ == 'builtins'
    assert type(l).__module__ == 'builtins'
    assert l.__class__.__module__ == 'builtins'
    assert s.__class__.__name__ == 'str'
    assert by.__class__.__name__ == 'bytes'
    pt = type_builtin_class__Point(1)
    assert pt.__class__ == type_builtin_class__Point
    assert type(pt) == type_builtin_class__Point
    assert type(pt) != type(l)
    assert pt.__class__ != s.__class__
    assert pt.__class__.__name__ == 'type_builtin_class__Point'
    assert pt.__class__.__module__ == 'typing_misc' or pt.__class__.__module__ == '__main__'


# ---- type_inference ----

class A:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


def test_type_inference() -> None:
    maybe_animals = list[A | None]()
    maybe_animals.append(A(1))
    maybe_animals.append(None)
    assert len(maybe_animals) == 2
    assert maybe_animals[1] is None
    count = 5
    name = 'natpy'
    assert count == 5
    assert name == 'natpy'
    scores = dict[str, int]()
    scores['a'] = 1
    assert scores['a'] == 1


# ---- typing_final ----

@final
class Frozen:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value

    @final
    def get(self) -> int:
        return self.value


f: Frozen = Frozen(42)


def test_typing_final() -> None:
    assert f.get() == 42
    print('final ok')


# ---- final_constants ----

GREETING: Final[str] = 'hello'


ANSWER: Final[int] = 42


PI: Final[float] = 3.5


IS_ENABLED: Final[bool] = True


# A module-level `Final[int]`/`Final[float]`/`Final[bool]` whose initializer
# is a compile-time constant (int/float/bool literal, or +,-,*,<<,>>,|,&,^
# over such, or a bare reference to an earlier one of these) lowers to a real
# C++ `constexpr` instead of the lazy per-module-init global every other
# module var uses (type_mapping.h's constexpr_eligible_final_module_vars) --
# `_MASK`'s own initializer here exercises exactly that: a reference to
# `_BITS` plus `<<`/`-` arithmetic, mirroring a real game's
# sparse_grid_data.py `_SPARSE_COORD_MASK = (1 << _SPARSE_COORD_BITS) - 1`.
_BITS: Final[int] = 4
_MASK: Final[int] = (1 << _BITS) - 1


class final_constants__Point:
    x: Final[int]
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y


ORIGIN: Final[final_constants__Point] = final_constants__Point(0, 0)


@dataclass(frozen=True)
@value_type
class final_constants__VecI:
    x: int
    y: int


# A `Final[@value_type]` constant: still a legal `Final` declaration and
# still write-once-enforced (sema/checker.cpp), but its initializer is a
# constructor call, not a literal -- so constexpr_eligible_final_module_vars
# correctly leaves it ineligible for constexpr lowering and it goes through
# the ordinary lazy module-var path, same as GREETING/ORIGIN above.
UNIT_VEC: Final[final_constants__VecI] = final_constants__VecI(1, 1)


def test_final_constants() -> None:
    assert GREETING == 'hello'
    assert ANSWER == 42
    assert PI == 3.5
    assert IS_ENABLED is True
    assert _BITS == 4
    assert _MASK == 15
    assert ORIGIN.x == 0
    assert ORIGIN.y == 0
    assert UNIT_VEC.x == 1
    assert UNIT_VEC.y == 1
    local_int: Final[int] = 10
    local_str: Final[str] = 'world'
    local_point: Final[final_constants__Point] = final_constants__Point(1, 2)
    assert local_int == 10
    assert local_str == 'world'
    assert local_point.x == 1
    assert local_point.y == 2
    p = final_constants__Point(3, 4)
    assert p.x == 3
    assert p.y == 4
    print(GREETING)
    print(ANSWER)
    print(local_int)


# ---- comprehensions ----

values: list[int] = [1, 2, 3, 4, 5, 6]


squares: list[int] = [v * v for v in values]


def above_threshold(vals: list[int], threshold: int) -> list[int]:
    return [v for v in vals if v > threshold]


def test_comprehensions() -> None:
    assert len(squares) == 6
    assert squares[0] == 1
    assert squares[5] == 36
    evens_squared: list[int] = [v * v for v in values if v % 2 == 0]
    assert len(evens_squared) == 3
    assert evens_squared[0] == 4
    assert evens_squared[1] == 16
    assert evens_squared[2] == 36
    by_square: dict[int, int] = {v: v * v for v in values}
    assert len(by_square) == 6
    assert by_square[3] == 9
    evens: set[int] = {v for v in values if v % 2 == 0}
    assert len(evens) == 3
    assert 4 in evens
    assert 3 not in evens
    xs: list[int] = [1, 2]
    ys: list[int] = [10, 20]
    combined: list[int] = [a + b for a in xs for b in ys if a != 1]
    assert len(combined) == 2
    assert combined[0] == 12
    assert combined[1] == 22
    result: list[int] = above_threshold(values, 3)
    assert len(result) == 3
    assert result[0] == 4
    assert result[1] == 5
    assert result[2] == 6


# A bare `Name` param default referencing one of the constexpr-eligible
# `Final` scalars above -- the gap render_final_name_default (type_mapping.cpp,
# called from emit_header.cpp's render_default_value_expr) fixes: previously
# this rendered an empty/zero `{}` default instead of the constant's real
# value. Covers a plain `int` default (`_MASK`), a plain `float` default
# (`PI`), and an `int | None` default bound to the same `Final[int]` constant
# (OptionalValue passing's `std::optional<int64_t>` accepts the bare literal
# text via its own implicit converting constructor, same as any other scalar
# literal default already relies on). A `Final[@value_type]` default
# (`UNIT_VEC` above) is deliberately not covered here: it isn't
# constexpr-eligible per `77d72aa` (its initializer is a constructor call,
# not a literal), so it's out of this fix's scope -- see NATPY_MIGRATION.md's
# a real game notes and this fix's own commit message for the scope rationale.
def with_final_scalar_defaults(n: int = _MASK, ratio: float = PI, opt: int | None = _MASK) -> int:
    result = n
    if opt is not None:
        result += opt
    return result


def test_final_constant_param_defaults() -> None:
    assert with_final_scalar_defaults() == 30
    assert with_final_scalar_defaults(1) == 16
    assert with_final_scalar_defaults(1, 2.0) == 16
    assert with_final_scalar_defaults(1, 2.0, None) == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_type_alias, test_type_alias.__name__)
    registry.add_test_method(test_type_as_value, test_type_as_value.__name__)
    registry.add_test_method(test_isinstance_dynamic_target, test_isinstance_dynamic_target.__name__)
    registry.add_test_method(test_type_builtin_class, test_type_builtin_class.__name__)
    registry.add_test_method(test_type_inference, test_type_inference.__name__)
    registry.add_test_method(test_typing_final, test_typing_final.__name__)
    registry.add_test_method(test_final_constants, test_final_constants.__name__)
    registry.add_test_method(test_final_constant_param_defaults, test_final_constant_param_defaults.__name__)
    registry.add_test_method(test_comprehensions, test_comprehensions.__name__)

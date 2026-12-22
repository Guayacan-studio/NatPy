# natpy-test: kind=case expect=run
# summary: non-nullable-by-default rules, control-flow narrowing, nullable value types, and Optional/Union
# exercises: nullability.md §4, nullability.md, value-vs-reference.md, 02-runtime-library/strings.md, collections.md, 01-type-system/nullability.md §3

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable, Optional, Union


# ---- nullability_guard_clause ----

def double_or_default(x: int | None) -> int:
    if x is None:
        return -1
    return x * 2


def shout_or_default(s: str | None) -> str:
    if s is None:
        return '?'
    return s + '!'


def double_via_not(x: int | None) -> int:
    if not x is not None:
        return -1
    return x * 2


def test_nullability_guard_clause() -> None:
    assert double_or_default(21) == 42
    assert double_or_default(None) == -1
    assert shout_or_default('hi') == 'hi!'
    assert shout_or_default(None) == '?'
    assert double_via_not(10) == 20
    assert double_via_not(None) == -1
    print('guard clause narrowing ok')


# ---- nullability_narrowing ----

class nullability_narrowing__A:

    def mtd(self, x: float) -> float:
        return x


def process(a: nullability_narrowing__A | None) -> float:
    assert a is not None
    return a.mtd(1.0)


def test_nullability_narrowing() -> None:
    assert process(nullability_narrowing__A()) == 1.0
    c: nullability_narrowing__A | None = nullability_narrowing__A()
    if c is not None:
        assert c.mtd(2.0) == 2.0


# ---- nullable_value_optional ----

def handle(x: int | None) -> int:
    if x is not None:
        return x
    return -1


def test_nullable_value_optional() -> None:
    assert handle(5) == 5
    assert handle(None) == -1
    present: int | None = 5
    absent: int | None = None
    assert present is not None
    assert absent is None
    if present is None:
        assert False
    else:
        assert True
    if absent is not None:
        assert False
    else:
        assert True
    values: list[int] = [1, 2, 3]
    assert 2 in values
    assert 4 not in values
    if 4 not in values:
        assert True
    else:
        assert False


# ---- nullable_string_mixed_compare ----

def greeting(name: str | None) -> str | None:
    if name is None:
        return None
    return name + '!'


def test_nullable_string_mixed_compare() -> None:
    assert greeting('y') == 'y!'
    assert 'y!' == greeting('y')
    assert greeting(None) != 'y!'
    assert greeting('y') != 'z!'
    print('nullable string mixed compare ok')


# ---- collections_nullable ----

class collections_nullable__A:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


maybe: list[collections_nullable__A | None] = list()


def test_collections_nullable() -> None:
    maybe.append(collections_nullable__A(1))
    maybe.append(None)
    assert len(maybe) == 2
    first: collections_nullable__A | None = maybe[0]
    assert first is not None
    if first is not None:
        assert first.value == 1
    assert maybe[1] is None


# ---- typing_optional_union ----

def maybe_double(x: Optional[int]) -> Optional[int]:
    if x is not None:
        return x * 2
    return None


def maybe_upper(s: Union[str, None]) -> Union[None, str]:
    if s is not None:
        return s + '!'
    return None


def test_typing_optional_union() -> None:
    assert maybe_double(5) == 10
    assert maybe_double(None) is None
    result: Union[str, None] = maybe_upper('hi')
    assert result is not None
    assert result == 'hi!'
    assert maybe_upper(None) is None
    print('optional/union ok')


# ---- nullable_value_field ----
# A `None` literal assigned into an `Optional[T]`-typed *value*-type
# field/local must lower to `= std::nullopt`, never `= nullptr` (the latter
# is a hard `std::optional<T>` compile error). Covers three assignment
# shapes: a leading `__init__` statement (hoisted into the C++
# member-initializer list), a later body statement, and a reassignment —
# exercised below with a small standalone class independent of any stdlib
# module's own behavior.


class nullable_value_field__Sample:
    gauss: float | None
    count: int | None

    def __init__(self, count: int | None) -> None:
        # Leading `self.field = None` / `self.field = param` statements:
        # promoted into the C++ member-initializer list (emit_constructor's
        # field_inits map), a code path distinct from an ordinary body
        # assignment.
        self.gauss = None
        self.count = count

    def set_gauss(self, v: float) -> None:
        self.gauss = v

    def clear_gauss(self) -> None:
        # An ordinary body `self.field = None` statement (emit_assign),
        # reached after the constructor has already run -- distinct from
        # the member-initializer-list path above.
        self.gauss = None

    def clear_count(self) -> None:
        self.count = None


def test_nullable_value_field() -> None:
    s = nullable_value_field__Sample(5)
    assert s.gauss is None
    assert s.count is not None
    assert s.count == 5
    s.set_gauss(1.5)
    assert s.gauss is not None
    assert s.gauss == 1.5
    s.clear_gauss()
    assert s.gauss is None
    s.clear_count()
    assert s.count is None
    no_count = nullable_value_field__Sample(None)
    assert no_count.count is None
    assert no_count.gauss is None
    print('nullable value field ok')


# ---- nullable_value_local_reassign ----


def local_reassign_to_none(flag: bool) -> float | None:
    # A bare `y = None` reassignment of an already-declared
    # `Optional[T]`-typed *value*-type local (emit_assign's Name-target
    # path) -- distinct from the field-assignment shapes above.
    y: float | None = 3.5
    if flag:
        y = None
    return y


def test_nullable_value_local_reassign() -> None:
    assert local_reassign_to_none(False) == 3.5
    assert local_reassign_to_none(True) is None
    print('nullable value local reassign ok')


# ---- nullable_value_chained_none ----


def test_nullable_value_chained_none() -> None:
    # Chained assignment (`a = b = None`) into two independently-declared
    # nullable value-typed locals -- exercises emit_assign's per-target (not
    # once for the whole statement) None-vs-nullopt decision.
    a: int | None = 1
    b: int | None = 2
    a = b = None
    assert a is None
    assert b is None
    a = b = 7
    assert a == 7
    assert b == 7
    print('nullable value chained none ok')


# ---- derived_to_base_optional ----
# A `Derived`-typed reference value flowing into a `Base | None` slot needs a
# single-step Ref<Derived> -> Ref<Base> -> NullableRef<Base> conversion, which
# C++ will not chain implicitly; codegen inserts an explicit `Ref<Base>(...)`
# upcast on the copy-initializer and `return` paths (call arguments already
# get the equivalent). Exercises param passing, assignment, `return`, the
# `Derived | None` -> `Base | None` case, a bare `None`, and isinstance
# narrowing back to `Derived` on the received parameter.


class derived_to_base_optional__Base:

    def label(self) -> str:
        return 'base'


class derived_to_base_optional__Derived(derived_to_base_optional__Base):

    def label(self) -> str:
        return 'derived'


def derived_to_base_optional__use(x: derived_to_base_optional__Base | None) -> str:
    if x is None:
        return 'none'
    if isinstance(x, derived_to_base_optional__Derived):
        return 'is-derived:' + x.label()
    return x.label()


def derived_to_base_optional__make(flag: bool) -> derived_to_base_optional__Base | None:
    if flag:
        return derived_to_base_optional__Derived()
    return None


def test_derived_to_base_optional() -> None:
    d: derived_to_base_optional__Derived = derived_to_base_optional__Derived()
    # Param: a Derived-typed local, then a bare Derived() temporary.
    assert derived_to_base_optional__use(d) == 'is-derived:derived'
    assert derived_to_base_optional__use(derived_to_base_optional__Derived()) == 'is-derived:derived'
    # Assignment: Derived() copy-initializing a `Base | None` local.
    y: derived_to_base_optional__Base | None = derived_to_base_optional__Derived()
    assert y is not None
    assert derived_to_base_optional__use(y) == 'is-derived:derived'
    # Return: a function whose body returns Derived() as `Base | None`.
    assert derived_to_base_optional__use(derived_to_base_optional__make(True)) == 'is-derived:derived'
    assert derived_to_base_optional__make(False) is None
    # None into `Base | None`.
    n: derived_to_base_optional__Base | None = None
    assert n is None
    assert derived_to_base_optional__use(n) == 'none'
    # `Derived | None` into `Base | None`: as an argument and via assignment.
    dn: derived_to_base_optional__Derived | None = derived_to_base_optional__Derived()
    assert derived_to_base_optional__use(dn) == 'is-derived:derived'
    passthrough: derived_to_base_optional__Base | None = dn
    assert derived_to_base_optional__use(passthrough) == 'is-derived:derived'
    # A plain Base value still binds to `Base | None`.
    b: derived_to_base_optional__Base = derived_to_base_optional__Base()
    assert derived_to_base_optional__use(b) == 'base'
    print('derived to base optional ok')


# ---- is_none_with_nullable_type_arguments ----

def nullable_pair() -> tuple[str | None, str | None]:
    return None, "b"


def test_is_none_with_nullable_type_arguments() -> None:
    names: list[str | None] = [None]
    table: dict[str, int | None] = {"a": None}
    pair: tuple[int | None, int] = (None, 1)
    call: Callable[[int | None], int | None] = lambda x: x
    maybe: list[int | None] | None = None
    assert names is not None and table is not None and pair is not None and call is not None
    assert not (nullable_pair() is None) and nullable_pair()[0] is None
    assert maybe is None


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_nullability_guard_clause, test_nullability_guard_clause.__name__)
    registry.add_test_method(test_nullability_narrowing, test_nullability_narrowing.__name__)
    registry.add_test_method(test_nullable_value_optional, test_nullable_value_optional.__name__)
    registry.add_test_method(test_nullable_string_mixed_compare, test_nullable_string_mixed_compare.__name__)
    registry.add_test_method(test_collections_nullable, test_collections_nullable.__name__)
    registry.add_test_method(test_typing_optional_union, test_typing_optional_union.__name__)
    registry.add_test_method(test_nullable_value_field, test_nullable_value_field.__name__)
    registry.add_test_method(test_nullable_value_local_reassign, test_nullable_value_local_reassign.__name__)
    registry.add_test_method(test_nullable_value_chained_none, test_nullable_value_chained_none.__name__)
    registry.add_test_method(test_derived_to_base_optional, test_derived_to_base_optional.__name__)
    registry.add_test_method(test_is_none_with_nullable_type_arguments,
                             test_is_none_with_nullable_type_arguments.__name__)

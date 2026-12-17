# natpy-test: kind=case expect=run
# summary: module functions named like runtime helpers (`unwrap`, `is_none`, `box`, `unbox`,
#   `make_ref`, ...) keep binding to the user's definition when called with runtime-typed
#   (`Ref<Derived>` for a `Base` parameter, `NullableRef`, list) arguments -- at module scope,
#   inside a generic function and inside a generic class method, where the call stays unqualified
#   and argument-dependent lookup also sees the runtime's namespace.
# exercises: 03-semantics/modules.md, 01-type-system/generics.md
from __future__ import annotations
from test_registry import ITestRegistry


class Base:
    tag: int

    def __init__(self, tag: int) -> None:
        self.tag = tag


class Derived(Base):
    pass

def unwrap(b: Base) -> int:
    return b.tag + 1

def is_none(b: Base) -> int:
    return b.tag + 2

def box(b: Base) -> int:
    return b.tag + 3

def unbox(b: Base) -> int:
    return b.tag + 4

def to_object(b: Base) -> int:
    return b.tag + 5

def make_ref(b: Base) -> int:
    return b.tag + 6

def make_init(b: Base) -> int:
    return b.tag + 7

def downcast_ref(b: Base) -> int:
    return b.tag + 8

def late_init_value(b: Base) -> int:
    return b.tag + 9

def variance_convert(b: Base) -> int:
    return b.tag + 10

def reversed_fallback(b: Base) -> int:
    return b.tag + 11

def normalize_slice(b: Base) -> int:
    return b.tag + 12

def normalize_and_check_index(b: Base) -> int:
    return b.tag + 13

def bound_method_trampoline(b: Base) -> int:
    return b.tag + 14

def make_bound_method_thunk(b: Base) -> int:
    return b.tag + 15

def set_storage_begin(b: Base) -> int:
    return b.tag + 16

def set_storage_end(b: Base) -> int:
    return b.tag + 17

def downcast_nullable_ref(b: Base | None) -> int:
    if b is None:
        return -1
    return b.tag + 100

def list_first(xs: list[int]) -> int:
    return xs[0]

def all_helpers(d: Derived) -> int:
    return unwrap(d) + is_none(d) + box(d) + unbox(d) + to_object(d) + make_ref(d) + make_init(d) + downcast_ref(d) + late_init_value(d) + variance_convert(d) + reversed_fallback(d) + normalize_slice(d) + normalize_and_check_index(d) + bound_method_trampoline(d) + make_bound_method_thunk(d) + set_storage_begin(d) + set_storage_end(d) + downcast_nullable_ref(d)


def generic_fn[T](item: T, d: Derived) -> int:
    total: int = unwrap(d) + is_none(d) + box(d) + unbox(d) + to_object(d) + make_ref(d) + make_init(d) + downcast_ref(d) + late_init_value(d) + variance_convert(d) + reversed_fallback(d) + normalize_slice(d) + normalize_and_check_index(d) + bound_method_trampoline(d) + make_bound_method_thunk(d) + set_storage_begin(d) + set_storage_end(d) + downcast_nullable_ref(d)
    maybe: Derived | None = d
    if maybe is not None:
        total += downcast_nullable_ref(maybe) + unwrap(maybe) + is_none(maybe)
    return total


class Holder[T]:
    item: T

    def __init__(self, item: T) -> None:
        self.item = item

    def run(self, d: Derived) -> int:
        total: int = unwrap(d) + is_none(d) + box(d) + unbox(d) + to_object(d) + make_ref(d) + make_init(d) + downcast_ref(d) + late_init_value(d) + variance_convert(d) + reversed_fallback(d) + normalize_slice(d) + normalize_and_check_index(d) + bound_method_trampoline(d) + make_bound_method_thunk(d) + set_storage_begin(d) + set_storage_end(d) + downcast_nullable_ref(d)
        maybe: Derived | None = None
        total += downcast_nullable_ref(maybe) + downcast_nullable_ref(d)
        return total


EXPECTED: int = 379


def test_module_scope() -> None:
    assert all_helpers(Derived(7)) == EXPECTED


def test_generic_function() -> None:
    d = Derived(7)
    assert generic_fn(1, d) == EXPECTED + (107 + 8 + 9)
    assert generic_fn("s", d) == EXPECTED + (107 + 8 + 9)


def test_generic_class_method() -> None:
    h = Holder[int](3)
    assert h.run(Derived(7)) == EXPECTED + 106
    hs = Holder[str]("x")
    assert hs.run(Derived(7)) == EXPECTED + 106


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_module_scope, test_module_scope.__name__)
    registry.add_test_method(test_generic_function, test_generic_function.__name__)
    registry.add_test_method(test_generic_class_method, test_generic_class_method.__name__)

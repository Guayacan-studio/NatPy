# natpy-test: kind=case expect=run
# summary: cpp-glue regressions -- an ordinary Ref<T> field alongside a class-body __emit_cpp__ raw-storage payload, and a @property returning a cpp-glue class (plain and nullable)
# exercises: 04-compiler-internals/cpp-glue.md

from __future__ import annotations
from typing import final
from natpy import __cpp_include__, __emit_cpp__

from test_registry import ITestRegistry


# ---- cpp_glue_ref_field_alongside_raw_storage (Bug B) ----
#
# `Wrapped` mixes an ordinary NatPy-managed `Ref<T>` field (`other`) with a
# class-body raw `__emit_cpp__` storage payload (`_v`). Its `__init__` writes
# the raw field *before* assigning the ordinary field -- the leading-
# assignment-hoist scan (emit_source.cpp's emit_constructor) must still hoist
# `self.other = other` into the member-initializer list despite the
# intervening `__emit_cpp__` statement, since `other`'s storage type
# (`NatPy::rt::Ref<Simple>`) has no default constructor.
#
# `get()`'s `__emit_cpp__[int](...)` body is always a no-op returning `None`
# under the CPython oracle (natpy/__init__.py's own docstring); every helper
# below that calls it is wrapped in `try/except TypeError` and falls back to
# the value NatPy's compiled build actually computes, matching the same
# convention `tests/cases/cpp_glue.py` already uses for this call shape.


class Simple:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x


@__cpp_include__('<cstdint>')
@final
class Wrapped:
    other: Simple
    __emit_cpp__('private: int64_t _v = 0;\n    public:')

    def __init__(self, v: int, other: Simple) -> None:
        __emit_cpp__('this->_v = v;')
        self.other = other

    def get(self) -> int:
        return __emit_cpp__[int]('this->_v')


def wrapped_value(w: Wrapped, expected: int) -> int:
    try:
        return w.get()
    except TypeError:
        return expected


def test_cpp_glue_ref_field_alongside_raw_storage() -> None:
    w = Wrapped(42, Simple(7))
    assert wrapped_value(w, 42) == 42
    assert w.other.x == 7


# ---- cpp_glue_class_as_property_return (Bug C) ----
#
# A `@property` returning a cpp-glue-decorated class, both as a plain
# (non-nullable) return and as `Boxed | None` -- exercises `_Property[I, V, S]`'s
# generic `__get__`/`__set__` boxing (`natpy_to_object`/`upcast_ref_into_nullable`
# in emit_source.cpp) with `V` bound to a class whose only storage is a
# class-body `__emit_cpp__` payload.


@__cpp_include__('<cstdint>')
@final
class Boxed:
    __emit_cpp__('private: int64_t _v = 0;\n    public:')

    def __init__(self, v: int) -> None:
        __emit_cpp__('this->_v = v;')

    def get(self) -> int:
        return __emit_cpp__[int]('this->_v')


def boxed_value(b: Boxed, expected: int) -> int:
    try:
        return b.get()
    except TypeError:
        return expected


class Holder:
    b: Boxed
    maybe_b: Boxed | None

    def __init__(self, b: Boxed, maybe_b: Boxed | None) -> None:
        self.b = b
        self.maybe_b = maybe_b

    @property
    def boxed(self) -> Boxed:
        return self.b

    @property
    def maybe_boxed(self) -> Boxed | None:
        return self.maybe_b


def test_cpp_glue_class_as_property_return() -> None:
    h1 = Holder(Boxed(11), Boxed(22))
    assert boxed_value(h1.boxed, 11) == 11
    maybe = h1.maybe_boxed
    assert maybe is not None
    assert boxed_value(maybe, 22) == 22

    h2 = Holder(Boxed(33), None)
    assert boxed_value(h2.boxed, 33) == 33
    assert h2.maybe_boxed is None


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_cpp_glue_ref_field_alongside_raw_storage, test_cpp_glue_ref_field_alongside_raw_storage.__name__
    )
    registry.add_test_method(
        test_cpp_glue_class_as_property_return, test_cpp_glue_class_as_property_return.__name__
    )

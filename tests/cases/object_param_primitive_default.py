# natpy-test: kind=case expect=run
# summary: a primitive literal default (int / float / bool / str) on a
#   parameter typed `object` or `object | None` is boxed into the
#   Ref<object> / NullableRef<object> slot, exactly as an ordinary boxed
#   call argument is. Calling with an explicit primitive argument boxes it
#   the same way; `cast` recovers the value on the read side. Plain Python
#   too, so it is oracle-differential against CPython.
# exercises: 01-type-system/value-vs-reference.md §6 (implicit boxing);
#   src/codegen/emit_header.cpp render_default_value_expr

from __future__ import annotations
from typing import cast
from test_registry import ITestRegistry


def with_int(x: object = 7) -> int:
    return cast(int, x)


def with_float(x: object = 1.5) -> float:
    return cast(float, x)


def with_bool(x: object = True) -> bool:
    return cast(bool, x)


def with_str(x: object = "hi") -> str:
    return cast(str, x)


def opt_int(x: object | None = 3) -> int:
    if x is None:
        return -1
    return cast(int, x)


def opt_float(x: object | None = 2.25) -> float:
    if x is None:
        return -1.0
    return cast(float, x)


def test_primitive_defaults_are_boxed() -> None:
    assert with_int() == 7
    assert with_float() == 1.5
    assert with_bool()
    assert with_str() == "hi"


def test_optional_object_primitive_defaults_are_boxed() -> None:
    assert opt_int() == 3
    assert opt_float() == 2.25


def test_explicit_primitive_args_are_boxed() -> None:
    assert with_int(42) == 42
    assert with_float(9.0) == 9.0
    assert not with_bool(False)
    assert with_str("bye") == "bye"


def test_optional_object_explicit_args() -> None:
    assert opt_int(11) == 11
    assert opt_int(None) == -1
    assert opt_float(None) == -1.0
    assert opt_float(4.5) == 4.5


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_primitive_defaults_are_boxed, test_primitive_defaults_are_boxed.__name__)
    registry.add_test_method(test_optional_object_primitive_defaults_are_boxed,
                             test_optional_object_primitive_defaults_are_boxed.__name__)
    registry.add_test_method(test_explicit_primitive_args_are_boxed, test_explicit_primitive_args_are_boxed.__name__)
    registry.add_test_method(test_optional_object_explicit_args, test_optional_object_explicit_args.__name__)

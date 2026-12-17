# natpy-test: kind=case expect=run
# summary: an `object | None`-typed local, narrowed by an `isinstance(x, T)`/`elif` chain
#   (bool/str/int/float arms), stored into a `dict[str, object | None]` value slot -- mirrors
#   a real game's real game/tiled/properties.py::parse_properties shape. A primitive
#   `bool`/`int`/`float` arm needs the narrowed value boxed back into the dict's `object` slot
#   (`box(unbox<T>(value))`), but `value`'s own C++ storage is still `NullableRef<object>` (the
#   declared, un-substituted `object | None` local) -- `unbox<T>` only accepts a non-nullable
#   `Ref<object>`, so the narrowed read must unwrap the nullable wrapper first (narrow_read_expr's
#   is_value_type_id branch, emit_source.cpp).
# exercises: value-vs-reference.md §6 (a flat value only ever inhabits an `object` slot boxed);
#   nullability.md §4 (narrowed-read conversion)

from __future__ import annotations

from typing import cast

from test_registry import ITestRegistry

type Entry = object | None
type Entries = dict[str, Entry]


def classify(value: object | None) -> Entries:
    result: Entries = {}
    if isinstance(value, bool):
        result["x"] = value
    elif isinstance(value, str):
        result["x"] = value
    elif isinstance(value, int):
        result["x"] = float(cast(int, value))
    elif isinstance(value, float):
        result["x"] = value
    else:
        raise ValueError(f"unsupported: {value!r}")
    return result


def test_bool_arm_boxes_narrowed_bool() -> None:
    r = classify(True)
    v = r["x"]
    assert isinstance(v, bool)
    assert v is True


def test_str_arm_keeps_narrowed_str() -> None:
    r = classify("hello")
    v = r["x"]
    assert isinstance(v, str)
    assert v == "hello"


def test_int_arm_widens_narrowed_int_to_float() -> None:
    r = classify(3)
    v = r["x"]
    assert isinstance(v, float)
    assert v == 3.0


def test_float_arm_keeps_narrowed_float() -> None:
    r = classify(3.5)
    v = r["x"]
    assert isinstance(v, float)
    assert v == 3.5


def test_unsupported_raises() -> None:
    raised = False
    try:
        classify(None)
    except ValueError:
        raised = True
    assert raised


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_bool_arm_boxes_narrowed_bool, test_bool_arm_boxes_narrowed_bool.__name__)
    registry.add_test_method(test_str_arm_keeps_narrowed_str, test_str_arm_keeps_narrowed_str.__name__)
    registry.add_test_method(test_int_arm_widens_narrowed_int_to_float, test_int_arm_widens_narrowed_int_to_float.__name__)
    registry.add_test_method(test_float_arm_keeps_narrowed_float, test_float_arm_keeps_narrowed_float.__name__)
    registry.add_test_method(test_unsupported_raises, test_unsupported_raises.__name__)

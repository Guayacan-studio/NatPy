# natpy-test: kind=case expect=run
# summary: dict[K, V].get(key, default) where V is `object` and the 2-argument default is a
#   primitive literal (int/float/bool/str) whose own static type differs from V. checker.cpp
#   already sets BoxAction::Box on such a default (the same boxing an ordinary `d[key] = 0`
#   assignment into a dict[str, object] gets), but emit_call's generic-nullable-type-param
#   argument wrapper (the `std::optional<T>(...)` wrap for a still-generic `default_value: V |
#   None` parameter) rebuilt its wrapper's `T` from the argument's own PRE-boxing static type
#   (`int`) instead of from what the (already-boxed) `arg_text` actually evaluates to
#   (`Ref<object>`) -- so the emitted call became `std::optional<int64_t>(NatPy::rt::box(...))`,
#   which doesn't compile (`Ref<object>` has no conversion to `std::optional<int64_t>`). Fixed by
#   building the wrapper's element type from `Ref<object>` whenever the argument node carries
#   `BoxAction::Box`, matching what `NatPy::rt::box(...)` actually returns.
# exercises: src/codegen/emit_source.cpp emit_call's generic-nullable-type-param argument wrap
from __future__ import annotations
from typing import Sequence, cast
from test_registry import ITestRegistry


def get_int_default(d: dict[str, object], key: str) -> int:
    return cast(int, d.get(key, 0))


def get_float_default(d: dict[str, object], key: str) -> float:
    return cast(float, d.get(key, 1.5))


def get_str_default(d: dict[str, object], key: str) -> str:
    return cast(str, d.get(key, "fallback"))


def test_dict_get_object_int_default_absent() -> None:
    d: dict[str, object] = {}
    assert get_int_default(d, "k") == 0


def test_dict_get_object_int_default_present() -> None:
    d: dict[str, object] = {}
    d["k"] = 5
    assert get_int_default(d, "k") == 5


def test_dict_get_object_float_default_absent() -> None:
    d: dict[str, object] = {}
    assert get_float_default(d, "k") == 1.5


def test_dict_get_object_str_default_present() -> None:
    d: dict[str, object] = {}
    d["k"] = "hi"
    assert get_str_default(d, "k") == "hi"


def test_dict_get_variable_tuple_default() -> None:
    d: dict[str, tuple[int, ...]] = {"a": (1, 2)}
    s: dict[str, Sequence[int]] = {}
    assert d.get("a", (3,)) == (1, 2) and d.get("b", (3,)) == (3,) and d.get("b", ()) == ()
    assert d.pop("a", (9,)) == (1, 2) and d.pop("a", (9, 8)) == (9, 8)
    assert len(s.get("k", (4, 5))) == 2 and len(s.get("k", range(3))) == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_dict_get_object_int_default_absent,
                              test_dict_get_object_int_default_absent.__name__)
    registry.add_test_method(test_dict_get_object_int_default_present,
                              test_dict_get_object_int_default_present.__name__)
    registry.add_test_method(test_dict_get_object_float_default_absent,
                              test_dict_get_object_float_default_absent.__name__)
    registry.add_test_method(test_dict_get_object_str_default_present,
                              test_dict_get_object_str_default_present.__name__)
    registry.add_test_method(test_dict_get_variable_tuple_default, test_dict_get_variable_tuple_default.__name__)

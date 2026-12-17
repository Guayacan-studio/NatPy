# natpy-test: kind=case expect=run
# summary: `global name; name = value` (a plain rebind, not `+=`) inside a function silently failed
#   to update the module-level binding as seen from a *different* function -- no compile error, just
#   stale data forever after. Root cause: checker.cpp's check_single_assign_target (the Name-target
#   half of a plain Assign, shared with AugAssign's dedicated check_aug_assign -- which never had
#   this bug, since it only ever calls type_expr(target) for a plain read, never declare_local)
#   never consulted the enclosing function's own `global` statements, so lookup_local always came up
#   empty for a module-level name and it unconditionally declare_local'd a brand-new function-local
#   scopes_ binding -- shadowing the real module global for the rest of that function. emit_source.cpp
#   mirrored the same shadowing 1:1: declare_or_assign_name emitted a fresh C++ local the first time a
#   name wasn't yet codegen-"declared", so the rebind compiled fine but the write never reached the
#   real namespace-scope C++ variable other functions read. Fixed by having the checker collect each
#   function's own `global` names (collect_global_names, stopping at nested def/lambda, mirroring the
#   existing `nonlocal` collector) and threading them through TypedFunctionBody::global_names so both
#   S5 (skip declare_local, resolve against own_.variables instead) and S6 (mark_declared up front,
#   exactly like a parameter) treat the name as already-bound -- never introducing a competing local.
# exercises: 03-semantics/modules.md

from __future__ import annotations
from test_registry import ITestRegistry

_counter: int = 0
_label: str = "unset"
_totals: dict[str, int] = {}


def bump_counter() -> None:
    global _counter
    # A plain rebind, not augmented assignment -- this is the exact shape that used to be lost.
    _counter = _counter + 100


def read_counter() -> int:
    return _counter


def rebind_counter_twice() -> None:
    global _counter
    _counter = 1
    _counter = 2


def relabel(new_label: str) -> None:
    global _label
    _label = new_label


def read_label() -> str:
    return _label


def reset_totals() -> None:
    global _totals
    fresh: dict[str, int] = {}
    fresh["a"] = 1
    _totals = fresh


def read_totals_a() -> int:
    return _totals["a"]


class Counter:
    def bump_via_method(self) -> None:
        global _counter
        _counter = 42


def test_plain_global_rebind_visible_in_other_function() -> None:
    bump_counter()
    assert read_counter() == 100


def test_repeated_global_rebind_keeps_latest_value() -> None:
    rebind_counter_twice()
    assert read_counter() == 2


def test_global_rebind_of_str() -> None:
    relabel("ready")
    assert read_label() == "ready"


def test_global_rebind_of_dict() -> None:
    reset_totals()
    assert read_totals_a() == 1


def test_global_rebind_from_method() -> None:
    Counter().bump_via_method()
    assert read_counter() == 42


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_plain_global_rebind_visible_in_other_function,
                              test_plain_global_rebind_visible_in_other_function.__name__)
    registry.add_test_method(test_repeated_global_rebind_keeps_latest_value,
                              test_repeated_global_rebind_keeps_latest_value.__name__)
    registry.add_test_method(test_global_rebind_of_str, test_global_rebind_of_str.__name__)
    registry.add_test_method(test_global_rebind_of_dict, test_global_rebind_of_dict.__name__)
    registry.add_test_method(test_global_rebind_from_method, test_global_rebind_from_method.__name__)

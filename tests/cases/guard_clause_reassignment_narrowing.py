# natpy-test: kind=case expect=run
# summary: a nullable-declared local narrowed once (guard-clause early return, `assert`, or a
#   prior plain reassignment) and then reassigned AGAIN later in the same scope to another
#   non-null value used to emit `<name>__narrowed = <name>__narrowed.unwrap();` -- calling
#   `.unwrap()` on a C++ value that is already a plain `Ref<T>` (established by the earlier
#   narrow), which has no such member ("no member named 'unwrap'"). New interaction bug between
#   PR #67 (guard-clause narrowing) and PR #69 (reassignment narrowing), distinct from the
#   "redefinition of X__narrowed" duplicate-declaration bug already fixed on PR #67's branch --
#   this one is a wrong-type codegen bug, not a duplicate C++ local. Reproduces a real game's
#   image_brush.py::fill regression (`source: SDL3TextureWrapper | None`, guard-clause-narrowed,
#   then `source = source.copy(alpha=...)` inside a nested `if`).
# exercises: nullability.md
from __future__ import annotations
from test_registry import ITestRegistry


class Widget:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def copy(self) -> Widget:
        return Widget(self.name + "_copy")


# The exact image_brush.py shape: guard-clause-narrow via `if not source: return`, then a plain
# reassignment to another non-null value INSIDE A NESTED `if`, then a read after that `if` closes.
def fill(source: Widget | None, flag: bool) -> str:
    if not source:
        return "none"
    if flag:
        source = source.copy()
    return source.name


# Same shape but the guard clause is spelled `is None` instead of `not source`.
def fill_is_none_guard(source: Widget | None, flag: bool) -> str:
    if source is None:
        return "none"
    if flag:
        source = source.copy()
    return source.name


# Guard clause established via `assert`, not an early return.
def fill_assert_guard(source: Widget | None, flag: bool) -> str:
    assert source is not None
    if flag:
        source = source.copy()
    return source.name


# The reassignment happens at the SAME nesting level as the guard clause (no nested `if` around
# the reassignment itself) -- isolates whether the nested-`if` specifically matters (it doesn't).
def fill_same_level_reassign(source: Widget | None) -> str:
    if not source:
        return "none"
    source = source.copy()
    return source.name


# A local already narrowed by a PRIOR reassignment (not a guard clause) gets reassigned a second
# time -- both narrows are PR #69's own mechanism, confirming the fix isn't guard-clause-specific.
def fill_double_reassign(source: Widget | None) -> str:
    if source is None:
        source = Widget("fallback")
    source = source.copy()
    return source.name


def test_guard_clause_then_reassign_in_nested_if() -> None:
    w = Widget("orig")
    assert fill(w, True) == "orig_copy"
    assert fill(w, False) == "orig"
    assert fill(None, True) == "none"


def test_is_none_guard_then_reassign() -> None:
    w = Widget("orig")
    assert fill_is_none_guard(w, True) == "orig_copy"
    assert fill_is_none_guard(None, False) == "none"


def test_assert_guard_then_reassign() -> None:
    w = Widget("orig")
    assert fill_assert_guard(w, True) == "orig_copy"
    assert fill_assert_guard(w, False) == "orig"


def test_same_level_reassign_after_guard() -> None:
    w = Widget("orig")
    assert fill_same_level_reassign(w) == "orig_copy"
    assert fill_same_level_reassign(None) == "none"


def test_double_reassignment_narrowing() -> None:
    w = Widget("orig")
    assert fill_double_reassign(w) == "orig_copy"
    assert fill_double_reassign(None) == "fallback_copy"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_guard_clause_then_reassign_in_nested_if, test_guard_clause_then_reassign_in_nested_if.__name__
    )
    registry.add_test_method(test_is_none_guard_then_reassign, test_is_none_guard_then_reassign.__name__)
    registry.add_test_method(test_assert_guard_then_reassign, test_assert_guard_then_reassign.__name__)
    registry.add_test_method(
        test_same_level_reassign_after_guard, test_same_level_reassign_after_guard.__name__
    )
    registry.add_test_method(test_double_reassignment_narrowing, test_double_reassignment_narrowing.__name__)

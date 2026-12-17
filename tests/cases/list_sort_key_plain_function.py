# natpy-test: kind=case expect=run
# summary: list.sort(key=a_plain_top_level_function)/sorted(items, key=a_plain_top_level_function) --
#   list.sort's key parameter (natpy_stdlib/builtins.py: `def sort[U = T](self, *, key: Callable[[T],
#   U] | None = None, reverse: bool = False)`) compiles to a C++ template method whose key parameter
#   is `std::optional<std::function<U(T)>>`. A bare top-level function's real C++ type is a raw
#   function pointer, which needs TWO chained implicit conversions to reach that (pointer ->
#   std::function, then std::function -> std::optional<std::function<...>>) -- C++ only ever applies
#   one implicit user-defined conversion at a single call site, so this failed outright ("no matching
#   member function for call to 'sort'" / "could not match 'std::optional<...>' against
#   '...(*)(...)'"), even for a plain primitive-only signature (int -> int) with no reference-typed
#   parameters at all -- a different, narrower shape than callable_value_ref_typed_param.py's
#   reference-parameter adapter case. Three gaps, all fixed:
#     1. render_kwonly_struct_literal (emit_source.cpp) had NO Callable-adapter detection at all --
#        unlike render_bound_args' positional-argument loop, a bare free-function reference passed as
#        a keyword-only argument (key= is keyword-only) reached the generic emit_expr fallback
#        completely unwrapped.
#     2. free_function_needs_callable_adapter's existing "needs wrapping" condition only checked for
#        a reference-typed-parameter ABI mismatch, so a primitive-only function skipped wrapping
#        entirely even when passed into an Optional[Callable]-typed target. Now returns true whenever
#        the destination is nullable (`target_nullable`), independent of the callee's own parameter
#        shapes.
#     3. Wrapping in std::function<...> alone still wasn't enough: template argument deduction for
#        `std::optional<std::function<U(T)>>` only matches when the ARGUMENT's own static type is
#        already structurally optional<function<...>> -- deduction does not look through
#        std::optional's converting constructor. emit_function_value_adapter's `wrap_optional` now
#        wraps the whole thing in an explicit `std::optional<std::function<...>>(...)` when the
#        target is nullable.
#   Confirmed via a real build that list_of_callables.py's plain-function identity comparisons
#   (list.count/.remove/.__contains__, which are never Optional[Callable]-typed) are unaffected by
#   target_nullable gating the new wrapping.
# exercises: 03-semantics/functions-and-calls.md, 05-stdlib/builtins.md

from __future__ import annotations
from test_registry import ITestRegistry


def negate(x: int) -> int:
    return -x


def by_length(s: str) -> int:
    return len(s)


def test_sort_key_plain_function() -> None:
    c: list[int] = [3, 1, 2]
    c.sort(key=negate)
    assert c == [3, 2, 1]


def test_sorted_key_plain_function() -> None:
    words: list[str] = ["ccc", "a", "bb"]
    result = sorted(words, key=by_length)
    assert result == ["a", "bb", "ccc"]


def test_sort_key_reverse_combo() -> None:
    c: list[int] = [3, 1, 2]
    c.sort(key=negate, reverse=True)
    assert c == [1, 2, 3]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_sort_key_plain_function, test_sort_key_plain_function.__name__)
    registry.add_test_method(test_sorted_key_plain_function, test_sorted_key_plain_function.__name__)
    registry.add_test_method(test_sort_key_reverse_combo, test_sort_key_reverse_combo.__name__)

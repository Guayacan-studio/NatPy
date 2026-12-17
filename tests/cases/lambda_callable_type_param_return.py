# natpy-test: kind=case expect=run
# summary: a lambda/closure passed directly (not a bare top-level function name) to any
#   Callable[...]-typed parameter, including an OPTIONAL keyword-only one whose declared type
#   mentions the callee's own type parameter (`list.sort`'s `key: Callable[[T], U] | None = None`,
#   known-gaps.md #3's first bullet). Root cause: checker.cpp's type_of_lambda never gave a literal
#   `lambda ...: ...` node a type of its own (only try_type_intrinsic_adapter's synthetic
#   builtin-name adapter did), so infer_generic_return_type's by_ast argument-type lookup found
#   nothing to bind U from -- U was left for C++ template deduction, which cannot see through the
#   non-deduced `std::optional<std::function<U (Ref<Elem>)>>` slot a lambda argument fills
#   ("no matching member function for call to 'sort'" / "could not match ... against ...(lambda)").
#   A plain top-level function name for the same `key=` (list_sort_key_plain_function.py) already
#   worked, since referenced_function/collect_callable_bindings special-cased a bare Name. Fixed by
#   having type_of_lambda synthesize a real `Callable[[P...], R]` type for every lambda whenever
#   its own parameter types came from a known context (an assignment target, a call argument's
#   declared Callable slot) -- the same precedent try_type_intrinsic_adapter already established,
#   just generalized to hand-written lambdas -- so the ordinary generic-argument-binding path
#   (collect_type_param_bindings) picks U up like any other typed argument.
# exercises: 04-compiler-internals/known-gaps.md #3, 03-semantics/functions-and-calls.md,
#   01-type-system/generics.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable


class Elem:
    x: int
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

    def as_tuple(self) -> tuple[int, int]:
        return self.x, self.y


def generic_apply[T, U](x: T, f: Callable[[T], U]) -> U:
    return f(x)


class Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def map[U](self, f: Callable[[T], U]) -> U:
        return f(self.value)


def test_list_sort_key_lambda_tuple_return() -> None:
    # The original repro: `U` only appears inside `key`'s Optional[Callable[[T], U]] slot, and the
    # lambda's own return expression (a tuple, not `T` itself) is what must bind `U`.
    items = [Elem(2, 1), Elem(1, 5), Elem(1, 2)]
    items.sort(key=lambda e: e.as_tuple())
    assert items[0].y == 2 and items[1].y == 5 and items[2].x == 2


def test_sorted_min_max_key_lambda() -> None:
    words: list[str] = ["ccc", "a", "bb"]
    assert sorted(words, key=lambda w: -len(w)) == ["ccc", "bb", "a"]
    nums = [5, 3, 9, 1]
    assert min(nums, key=lambda n: -n) == 9
    assert max(nums, key=lambda n: -n) == 1


def test_filter_map_lambda() -> None:
    evens: list[int] = list(filter(lambda x: x % 2 == 0, [1, 2, 3, 4, 5, 6]))
    assert evens == [2, 4, 6]
    doubled: list[int] = list(map(lambda x: x * 2, [1, 2, 3]))
    assert doubled == [2, 4, 6]


def test_lambda_in_optional_callable_variable() -> None:
    f: Callable[[int], int] | None = lambda a: a + 1
    assert f is not None
    assert f(41) == 42


def test_lambda_passed_to_user_generic_function() -> None:
    assert generic_apply(10, lambda n: n * n) == 100
    assert generic_apply("hi", lambda s: len(s) * 2) == 4


def test_lambda_passed_to_generic_method_on_generic_class() -> None:
    box: Box[int] = Box(21)
    assert box.map(lambda v: v * 2) == 42


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_list_sort_key_lambda_tuple_return, test_list_sort_key_lambda_tuple_return.__name__)
    registry.add_test_method(test_sorted_min_max_key_lambda, test_sorted_min_max_key_lambda.__name__)
    registry.add_test_method(test_filter_map_lambda, test_filter_map_lambda.__name__)
    registry.add_test_method(
        test_lambda_in_optional_callable_variable, test_lambda_in_optional_callable_variable.__name__
    )
    registry.add_test_method(
        test_lambda_passed_to_user_generic_function, test_lambda_passed_to_user_generic_function.__name__
    )
    registry.add_test_method(
        test_lambda_passed_to_generic_method_on_generic_class,
        test_lambda_passed_to_generic_method_on_generic_class.__name__,
    )

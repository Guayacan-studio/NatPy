# natpy-test: kind=case expect=run
# summary: `next(iterable[, default])` had no NatPy support at all -- natpy_stdlib/builtins.py
#   declares no free `next()` (its iterator protocol splits CPython's single next() into
#   `__next__() -> bool` (advance) + `__value__() -> T` (read), builtins.py's `_Iterator[T]`), so
#   a bare `next(...)` call fell through checker.cpp's type_of_call entirely, typed as nothing,
#   and emitted as a raw (nonexistent) C++ function call -- `next(autos, nullptr) || ...` failed
#   to compile, and the enclosing `or`'s own fallback typing silently produced `bool`, corrupting
#   the whole expression's type (a real game's grid_panel.py `_arrange_dimension`:
#   `treat_as_star = None if has_stars else (next(autos, None) or definitions[-1])`, reverted to
#   manual loops as a stopgap before this fix). Fixed by recognizing `next()` directly in
#   checker.cpp's type_of_call (mirroring max/min's own argc-dispatch precedent) over any
#   argument element_type_of_iterable can resolve -- a real `_Iterator[T]`/`_Iterable[T]` or a
#   plain `list[T]` (a genexpr's own eager-list compilation) alike, since `list[T]` itself
#   declares `__iter__() -> _Iterator[T]` -- and lowering it in emit_source.cpp into a
#   `__iter__()`+`__next__()`+`__value__()` IIFE that returns the default (2-arg form, itself
#   type-merged with the element type the same None-widening way a ternary's branches are) or
#   raises StopIteration (1-arg form, matching real Python) on exhaustion.
# exercises: 05-stdlib/builtins.md, 03-semantics/control-flow.md

from __future__ import annotations
from collections.abc import Iterator
from test_registry import ITestRegistry
from collections.abc import Iterator


class Item:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value

    def get_type(self) -> int:
        return self.value


def find_star_or_last(items: list[Item], target_type: int) -> Item | None:
    # The real a real game shape: a genexpr (eagerly compiled to `list[T]`) filtered by a
    # predicate, then `next(..., None) or <fallback>`.
    matches = (d for d in reversed(items) if d.get_type() == target_type)
    return next(matches, None) or items[-1]


def first_or_raise(items: list[Item]) -> Item:
    it = iter(items)
    return next(it)


def gen_values() -> Iterator[int]:
    yield 1
    yield 2
    yield 3


def next_of_bare_generator_call() -> int:
    # `next()` called directly on a generator-function call result, never bound to a local first
    # (a real game's NATPY_MIGRATION.md localization.py notes): the argument's raw C++ type is the
    # bare coroutine handle `NatPy::rt::GeneratorImpl<T>` (generator.h), which has no
    # `__iter__()`/`__next__()`/`__value__()` members at all -- the general `next()` lowering's
    # `(it_expr)->__iter__()` doesn't even compile against it.
    return next(gen_values())


def next_of_bound_generator_local_twice() -> tuple[int, int]:
    # The other documented shape: a generator-function call bound to a local first
    # (`csv_reader = reader(...); next(csv_reader)`, skipping a CSV header row), then `next()`
    # called on it more than once -- each call must keep driving the *same* underlying coroutine
    # forward, not restart it.
    it = gen_values()
    first = next(it)
    second = next(it)
    return (first, second)


def next_of_generator_local_raises_when_exhausted() -> bool:
    it = gen_values()
    next(it)
    next(it)
    next(it)
    try:
        next(it)
    except StopIteration:
        return True
    return False


def next_of_generator_local_then_for_loop() -> list[int]:
    # The real motivating shape from a real game's csv-header-skip workaround: one manual next()
    # call to consume the first item, then a `for` loop drains the rest of the same generator.
    it = gen_values()
    first = next(it)
    rest: list[int] = [first]
    for v in it:
        rest.append(v)
    return rest


def test_next_two_arg_finds_match() -> None:
    items: list[Item] = [Item(0), Item(1), Item(0)]
    result: Item | None = find_star_or_last(items, 1)
    assert result is not None
    assert result.value == 1


def test_next_two_arg_falls_back_to_default_or_expr() -> None:
    items: list[Item] = [Item(0), Item(0)]
    result: Item | None = find_star_or_last(items, 1)
    assert result is not None
    assert result.value == 0


def test_next_one_arg_returns_first() -> None:
    items: list[Item] = [Item(7), Item(1)]
    assert first_or_raise(items).value == 7


def test_next_one_arg_raises_on_empty() -> None:
    items: list[Item] = []
    raised = False
    try:
        first_or_raise(items)
    except Exception:
        raised = True
    assert raised


def test_next_of_bare_generator_call() -> None:
    assert next_of_bare_generator_call() == 1


def test_next_of_bound_generator_local_twice() -> None:
    first, second = next_of_bound_generator_local_twice()
    assert first == 1
    assert second == 2


def test_next_of_generator_local_raises_when_exhausted() -> None:
    assert next_of_generator_local_raises_when_exhausted()


def test_next_of_generator_local_then_for_loop() -> None:
    result = next_of_generator_local_then_for_loop()
    assert len(result) == 3
    assert result[0] == 1
    assert result[1] == 2
    assert result[2] == 3


def first_or_none(xs: list[int]) -> int | None:
    # `next(x, default)` cannot raise StopIteration: these are inferred noexcept (noexcept-inference.md §6).
    return next(iter(xs), None)


def first_or_default_set(xs: set[int]) -> int:
    return next(iter(xs), -1)


def first_char_or_empty(s: str) -> str:
    return next(iter(s), "")


def first_of_bound_iter_twice(xs: list[int]) -> int:
    it = iter(xs)
    a = next(it, 0)
    b = next(it, 0)
    return a * 10 + b


def first_positive_double(xs: list[int]) -> int | None:
    return next((x * 2 for x in xs if x > 0), None)


def first_gen_or_default() -> int:
    return next(gen_values(), -1)


def gen_local_defaults() -> list[int]:
    g = gen_values()
    out: list[int] = []
    for _ in range(5):
        out.append(next(g, -1))
    return out


def test_next_default_in_nothrow_functions() -> None:
    assert first_or_none([4, 5]) == 4
    assert first_or_none([]) is None
    assert first_or_default_set({9}) == 9
    assert first_or_default_set(set()) == -1
    assert first_char_or_empty("hi") == "h"
    assert first_char_or_empty("") == ""
    assert first_of_bound_iter_twice([1, 2, 3]) == 12
    assert first_of_bound_iter_twice([1]) == 10
    assert first_of_bound_iter_twice([]) == 0
    assert first_positive_double([-1, 0, 3, 4]) == 6
    assert first_positive_double([-1]) is None
    assert first_gen_or_default() == 1
    result = gen_local_defaults()
    assert result[0] == 1 and result[2] == 3 and result[3] == -1 and result[4] == -1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_next_two_arg_finds_match, test_next_two_arg_finds_match.__name__)
    registry.add_test_method(
        test_next_two_arg_falls_back_to_default_or_expr, test_next_two_arg_falls_back_to_default_or_expr.__name__
    )
    registry.add_test_method(test_next_one_arg_returns_first, test_next_one_arg_returns_first.__name__)
    registry.add_test_method(test_next_one_arg_raises_on_empty, test_next_one_arg_raises_on_empty.__name__)
    registry.add_test_method(test_next_of_bare_generator_call, test_next_of_bare_generator_call.__name__)
    registry.add_test_method(test_next_of_bound_generator_local_twice, test_next_of_bound_generator_local_twice.__name__)
    registry.add_test_method(test_next_of_generator_local_raises_when_exhausted,
                              test_next_of_generator_local_raises_when_exhausted.__name__)
    registry.add_test_method(test_next_of_generator_local_then_for_loop,
                              test_next_of_generator_local_then_for_loop.__name__)
    registry.add_test_method(test_next_default_in_nothrow_functions, test_next_default_in_nothrow_functions.__name__)

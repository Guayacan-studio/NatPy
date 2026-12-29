# natpy-test: kind=native-only expect=run
# summary: itertools finite tier (chain/islice/groupby) + infinite tier (count/cycle/repeat)
# exercises: runtime/python/natpy_stdlib/itertools.py
#
# `native-only`, not a differential `kind=case` fixture, because two of
# `itertools.py`'s own signature deviations (see that module's docstring)
# cannot be differentially tested against the real CPython oracle
# (`chain(*iterables)` itself matches CPython and is covered differentially
# by tests/cases/vararg_generic_element_type.py):
#
# - `groupby` returns an eagerly-built `list[tuple[K, list[T]]]`, forced by
#   a confirmed NatPy codegen gap (generic free function calls whose result
#   is stored unannotated, or driven by a `for` loop, don't get their
#   declaration-time type parameters substituted with this call's concrete
#   types -- see the module docstring for the full story, confirmed even
#   with `sorted()`). Consuming it requires an explicitly, concretely
#   re-annotated local at each call site, a NatPy-only workaround.
#
# `native-only` builds and runs the NatPy binary only, self-checked via
# assert/exit code, no oracle comparison.

from __future__ import annotations
from typing import Iterable
from itertools import chain, islice, groupby, count, cycle, repeat


def _assert_equal_int_lists(actual: list[int], expected: list[int]) -> None:
    assert len(actual) == len(expected)
    i = 0
    while i < len(actual):
        assert actual[i] == expected[i]
        i += 1


def _assert_equal_str_lists(actual: list[str], expected: list[str]) -> None:
    assert len(actual) == len(expected)
    i = 0
    while i < len(actual):
        assert actual[i] == expected[i]
        i += 1


# ---- itertools_chain ----


def itertools_chain__main() -> None:
    a: list[int] = [1, 2, 3]
    b: list[int] = [4, 5]
    c: list[int] = [6]

    collected: list[int] = []
    for x in chain(a, b, c):
        collected.append(x)
    _assert_equal_int_lists(collected, [1, 2, 3, 4, 5, 6])

    collected2: list[int] = []
    for x in chain(a, b):
        collected2.append(x)
    _assert_equal_int_lists(collected2, [1, 2, 3, 4, 5])

    empty_list: list[int] = []
    collected3: list[int] = []
    for x in chain(empty_list):
        collected3.append(x)
    empty_expected: list[int] = []
    _assert_equal_int_lists(collected3, empty_expected)


def test_itertools_chain() -> None:
    itertools_chain__main()


# ---- itertools_islice ----


def itertools_islice__main() -> None:
    data: list[int] = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]

    stop_only: list[int] = []
    for x in islice(data, 0, 4):
        stop_only.append(x)
    _assert_equal_int_lists(stop_only, [0, 1, 2, 3])

    start_stop: list[int] = []
    for x in islice(data, 2, 6):
        start_stop.append(x)
    _assert_equal_int_lists(start_stop, [2, 3, 4, 5])

    with_step: list[int] = []
    for x in islice(data, 1, 9, 2):
        with_step.append(x)
    _assert_equal_int_lists(with_step, [1, 3, 5, 7])

    # 2-arg form: islice(iterable, stop) -- start defaults to 0.
    two_arg_stop: list[int] = []
    for x in islice(data, 4):
        two_arg_stop.append(x)
    _assert_equal_int_lists(two_arg_stop, [0, 1, 2, 3])

    step3: list[int] = []
    for x in islice(data, 0, 10, 3):
        step3.append(x)
    _assert_equal_int_lists(step3, [0, 3, 6, 9])


def test_itertools_islice() -> None:
    itertools_islice__main()


# ---- itertools_groupby ----


def itertools_groupby__main() -> None:
    # `first_letter` is a *nested* def (a `std::function` value once
    # compiled), not a module-level free function (a raw C++ function
    # pointer) -- required here, not stylistic: `groupby`'s `key` parameter
    # is `std::function<K(T)>`, and C++ template argument deduction cannot
    # deduce `K` through the implicit conversion from a raw function
    # pointer to `std::function` (a non-deduced context) -- confirmed by
    # this exact call failing to compile with a module-level `key` function
    # ("no matching function for call to 'groupby'"). A `std::function`
    # value (what a nested def already compiles to) matches the parameter
    # shape directly, so `K`/`T` deduce fine.
    def first_letter(s: str) -> str:
        return s[0]

    words: list[str] = ["ant", "apple", "bear", "bee", "cat", "ant", "ape"]

    groups: list[tuple[str, list[str]]] = groupby(words, first_letter)
    keys: list[str] = []
    sizes: list[int] = []
    for item in groups:
        keys.append(item[0])
        sizes.append(len(item[1]))

    # "a"-run (ant, apple), "b"-run (bear, bee), "c"-run (cat), then a
    # SEPARATE later "a"-run (ant, ape) -- consecutive-only, not merged.
    _assert_equal_str_lists(keys, ["a", "b", "c", "a"])
    _assert_equal_int_lists(sizes, [2, 2, 1, 2])
    _assert_equal_str_lists(groups[0][1], ["ant", "apple"])
    _assert_equal_str_lists(groups[3][1], ["ant", "ape"])

    empty_words: list[str] = []
    empty_groups: list[tuple[str, list[str]]] = groupby(empty_words, first_letter)
    assert len(empty_groups) == 0


def test_itertools_groupby() -> None:
    itertools_groupby__main()


# ---- itertools_count ----


def itertools_count__main() -> None:
    default_start: list[int] = []
    for x in count():
        if len(default_start) >= 5:
            break
        default_start.append(x)
    _assert_equal_int_lists(default_start, [0, 1, 2, 3, 4])

    custom: list[int] = []
    for x in count(10, 5):
        if len(custom) >= 4:
            break
        custom.append(x)
    _assert_equal_int_lists(custom, [10, 15, 20, 25])

    negative_step: list[int] = []
    for x in count(3, -1):
        if len(negative_step) >= 4:
            break
        negative_step.append(x)
    _assert_equal_int_lists(negative_step, [3, 2, 1, 0])

    via_islice: list[int] = []
    for x in islice(count(100), 3):
        via_islice.append(x)
    _assert_equal_int_lists(via_islice, [100, 101, 102])


def test_itertools_count() -> None:
    itertools_count__main()


# ---- itertools_cycle ----


def itertools_cycle__main() -> None:
    src: list[int] = [1, 2, 3]
    collected: list[int] = []
    for x in cycle(src):
        if len(collected) >= 8:
            break
        collected.append(x)
    _assert_equal_int_lists(collected, [1, 2, 3, 1, 2, 3, 1, 2])

    empty_src: list[int] = []
    empty_collected: list[int] = []
    for x in cycle(empty_src):
        empty_collected.append(x)
    empty_expected: list[int] = []
    _assert_equal_int_lists(empty_collected, empty_expected)

    via_islice: list[int] = []
    for x in islice(cycle(src), 0, 7):
        via_islice.append(x)
    _assert_equal_int_lists(via_islice, [1, 2, 3, 1, 2, 3, 1])


def test_itertools_cycle() -> None:
    itertools_cycle__main()


# ---- itertools_repeat ----


def itertools_repeat__main() -> None:
    fixed: list[int] = []
    for x in repeat(7, 3):
        fixed.append(x)
    _assert_equal_int_lists(fixed, [7, 7, 7])

    zero_times: list[int] = []
    for x in repeat(9, 0):
        zero_times.append(x)
    zero_expected: list[int] = []
    _assert_equal_int_lists(zero_times, zero_expected)

    unbounded: list[int] = []
    for x in repeat(4):
        if len(unbounded) >= 5:
            break
        unbounded.append(x)
    _assert_equal_int_lists(unbounded, [4, 4, 4, 4, 4])


def test_itertools_repeat() -> None:
    itertools_repeat__main()


def __main__() -> int:
    test_itertools_chain()
    test_itertools_islice()
    test_itertools_groupby()
    test_itertools_count()
    test_itertools_cycle()
    test_itertools_repeat()
    return 0

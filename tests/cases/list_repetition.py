# natpy-test: kind=case expect=run
# summary: `list[T] * int` / `int * list[T]` repetition -- previously unsupported (list[T] declared
#   no __mul__/__rmul__ dunder at all, so the checker's generic BinOp(Mult) dunder-dispatch fell
#   through to "no matching operator overload"). NATPY_MIGRATION.md's workaround was an explicit
#   `for _ in range(n): xs.append(x)` fill loop. Fixed purely in the stdlib
#   (natpy_stdlib/builtins.py's list[T].__mul__/__rmul__) -- the checker's dunder-dispatch
#   machinery for BinOp already generically supports this shape, it just needed the methods
#   declared. Result is a NEW list; reference-category elements are repeated by reference (same
#   object, not deep-copied), matching CPython's own `[obj] * 3` aliasing.
from __future__ import annotations
from test_registry import ITestRegistry


class Counter:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


def test_list_mult_scalar() -> None:
    xs: list[int] = [0] * 5
    assert len(xs) == 5
    i: int = 0
    while i < 5:
        assert xs[i] == 0
        i = i + 1


def test_int_mult_list() -> None:
    xs: list[int] = 3 * [7, 8]
    assert len(xs) == 6
    assert xs[0] == 7
    assert xs[1] == 8
    assert xs[2] == 7
    assert xs[3] == 8
    assert xs[4] == 7
    assert xs[5] == 8


def test_list_mult_zero_and_negative() -> None:
    xs: list[int] = [1, 2, 3] * 0
    assert len(xs) == 0
    ys: list[int] = [1, 2, 3] * -2
    assert len(ys) == 0


def test_list_mult_aliases_reference_elements() -> None:
    c: Counter = Counter(0)
    xs: list[Counter] = [c] * 3
    assert len(xs) == 3
    xs[0].value = 42
    assert xs[1].value == 42
    assert xs[2].value == 42
    assert xs[0] is xs[1]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_list_mult_scalar, test_list_mult_scalar.__name__)
    registry.add_test_method(test_int_mult_list, test_int_mult_list.__name__)
    registry.add_test_method(test_list_mult_zero_and_negative, test_list_mult_zero_and_negative.__name__)
    registry.add_test_method(test_list_mult_aliases_reference_elements,
                              test_list_mult_aliases_reference_elements.__name__)

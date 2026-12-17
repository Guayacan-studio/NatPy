# natpy-test: kind=case expect=run
# summary: a list slice assignment takes any iterable of the element type, as in CPython (and as `extend`/`for`/
#   an `Iterable[T]` argument already do in NatPy) -- a tuple display, fixed-tuple and `tuple[T, ...]`
#   variables, an `Iterable[T]` variable, a list, an empty list, a generator, the list itself, an extended
#   (step 2) slice, and the length-mismatch ValueError; a tuple also enters a `T | Iterable[T]` union slot (a list-holding
#   class's own overloaded `__setitem__` value, a parameter) through its `Iterable[T]` arm
# exercises: 02-runtime-library/collections.md, 02-runtime-library/tuple.md
from __future__ import annotations

from typing import Iterable
from typing import overload

from test_registry import ITestRegistry


class Thing:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class Counted[T]:
    items: list[T]
    stores: int

    def __init__(self) -> None:
        self.items = []
        self.stores = 0

    @overload
    def __setitem__(self, key: int, value: T) -> None: ...
    @overload
    def __setitem__(self, key: slice, value: Iterable[T]) -> None: ...
    def __setitem__(self, key: int | slice, value: T | Iterable[T]) -> None:
        # Each expansion's own `value` is already the concrete type (`T` or `Iterable[T]`, unions.md).
        self.stores += 1
        if isinstance(key, slice):
            self.items[key] = list(value)
        else:
            self.items[key] = value


def count(value: Thing | Iterable[Thing]) -> int:
    # `isinstance(value, Iterable)` (bare, no type argument) isn't meaningful
    # in NatPy's monomorphized world, and `isinstance(value, Iterable[Thing])`
    # (subscripted) isn't valid in real Python either -- so each expansion is
    # told apart by testing the *other*, non-generic arm instead (each copy
    # already has the right concrete type; this isinstance() folds
    # statically per unions.md, same as `name_of`'s `Cat | str` above).
    if isinstance(value, Thing):
        return 1
    return len(list(value))


def ns(xs: list[Thing]) -> list[int]:
    return [x.n for x in xs]


def test_tuple_sources() -> None:
    xs: list[Thing] = []
    xs[:] = (Thing(1),)
    assert ns(xs) == [1]
    pair = (Thing(2), Thing(3))
    xs[1:] = pair
    assert ns(xs) == [1, 2, 3]
    var: tuple[Thing, ...] = (Thing(9),)
    xs[0:2] = var
    assert ns(xs) == [9, 3]


def test_tuple_into_union_slot() -> None:
    cs = Counted[Thing]()
    cs.items.append(Thing(0))
    cs[:] = (Thing(4),)
    assert ns(cs.items) == [4] and cs.stores == 1
    cs[0] = Thing(5)
    assert ns(cs.items) == [5] and cs.stores == 2
    assert count((Thing(1), Thing(2))) == 2
    assert count(Thing(1)) == 1


def test_iterable_and_list_sources() -> None:
    ys = [1, 2, 3, 4]
    src: Iterable[int] = [7, 8]
    ys[1:3] = src
    assert ys == [1, 7, 8, 4]
    ys[:1] = [0, 0]
    assert ys == [0, 0, 7, 8, 4]
    ys[3:] = []
    assert ys == [0, 0, 7]
    base = [0, 1, 2]
    ys[:] = (x * 2 for x in base)
    assert ys == [0, 2, 4]


def test_self_and_extended_slice() -> None:
    zs = [1, 2, 3]
    zs[1:2] = zs
    assert zs == [1, 1, 2, 3, 3]
    ws = [0, 0, 0, 0]
    ws[::2] = (5, 6)
    assert ws == [5, 0, 6, 0]
    try:
        ws[::2] = (1,)
        assert False
    except ValueError:
        pass


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_tuple_sources, test_tuple_sources.__name__)
    registry.add_test_method(test_tuple_into_union_slot, test_tuple_into_union_slot.__name__)
    registry.add_test_method(test_iterable_and_list_sources, test_iterable_and_list_sources.__name__)
    registry.add_test_method(test_self_and_extended_slice, test_self_and_extended_slice.__name__)

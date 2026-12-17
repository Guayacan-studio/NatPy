# natpy-test: kind=case expect=run
# summary: a class defining only __iter__ (no nominal Iterable[T] base) passed where Iterable[T]
#   is declared -- real CPython/mypy accept this structurally (Iterable is one of the ABCs CPython
#   recognizes via any object with __iter__: collections.abc.Iterable.__subclasshook__). Before
#   this fixture's own fix, NatPy's checker silently accepted the call too, but codegen then
#   emitted an uncompilable static_cast (no nominal relation to cast from) -- a checker/codegen
#   disagreement, not merely an unsupported shape. interface.cpp's
#   synthesize_structural_iterable_bases now turns a class's own structural `__iter__() ->
#   Iterator[T]` into a real, nominal `_Iterable[T]` base at S4 (ordinary interface inheritance,
#   not a wrapper view) before any nominal-relationship check runs, so this now genuinely
#   compiles and dispatches correctly -- not merely rejected with a diagnostic.
# exercises: 03-semantics/generic-variance.md, 01-type-system/classes-inheritance.md
from __future__ import annotations

from typing import Iterable
from typing import Iterator
from test_registry import ITestRegistry


class isc__Item:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


# Only __iter__, no `Iterable[isc__Item]` base -- structurally an Iterable[isc__Item] under real
# Python/mypy, and now genuinely, nominally one under NatPy too.
class isc__Group:
    __items: list[isc__Item]

    def __init__(self) -> None:
        self.__items = [isc__Item(1), isc__Item(2), isc__Item(3)]

    def __iter__(self) -> Iterator[isc__Item]:
        return iter(self.__items)


def isc__total(items: Iterable[isc__Item]) -> int:
    total = 0
    for x in items:
        total += x.value

    return total


def test_structural_iterable_argument() -> None:
    g = isc__Group()
    assert isc__total(g) == 6


def test_structural_iterable_direct_for_loop_unaffected() -> None:
    # The plain, already-working direct-iteration path (no Iterable[T]-typed slot involved) must
    # keep working unchanged.
    g = isc__Group()
    total = 0
    for x in g:
        total += x.value

    assert total == 6


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_structural_iterable_argument, test_structural_iterable_argument.__name__)
    registry.add_test_method(
        test_structural_iterable_direct_for_loop_unaffected, test_structural_iterable_direct_for_loop_unaffected.__name__
    )

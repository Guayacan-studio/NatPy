# natpy-test: kind=case expect=run
# summary: a bare (no explicit `[T]` bracket, no receiver-class substitution) call to a still-
#   generic free/stdlib function -- `max((x for x in c))`, `reversed(items)` -- left its return
#   type as the literal unresolved type parameter `T` when checker.cpp's type_of_bound_call had
#   nothing to substitute it with. Invisible for a call whose result is only ever used inline
#   (`assert first_of(nums) == 10`, generics.md's own test), but a hard C++ compile error
#   ("unknown type name 'T'") the moment the result is bound to an unannotated local, including
#   through an IfExp ternary's branch merge (a real game's grid_panel.py `_max_size` helper:
#   `max((d.get_size(child.desired_size) for child in cells)) if cells else 0`, reverted to a
#   manual loop as a stopgap before this fix). Fixed generally via
#   checker.cpp::infer_generic_return_type, which infers each type param's concrete binding from
#   the call's own already-typed, already-bound arguments (mirroring the vararg element-type
#   inference type_and_bind_args already did) and substitutes it into the return type -- not a
#   narrow pattern-match on the ternary shape.
# exercises: 01-type-system/generics.md, 05-stdlib/builtins.md

from __future__ import annotations
from test_registry import ITestRegistry
from dataclasses import dataclass


@dataclass
class Size:
    width: int
    height: int


@dataclass
class IDefinitionBase:
    def get_size(self, size: Size) -> int:
        raise NotImplementedError()


class ColumnDefinition(IDefinitionBase):
    def get_size(self, size: Size) -> int:
        return size.width


@dataclass
class UIElement:
    desired_size: Size


def _max_size(d: IDefinitionBase, cells: list[UIElement]) -> int:
    """`max(d.get_size(child.desired_size) for child in cells)` with a 0 default."""
    return max((d.get_size(child.desired_size) for child in cells)) if cells else 0


def _first_of_reversed(items: list[int]) -> int:
    # A bare generic call assigned straight to an unannotated local (no ternary at all) is
    # the same underlying gap -- `reversed[T](items: Iterable[T]) -> Iterator[T]` bare-called
    # here, then iterated, needs its own T inferred from `items` the same way `max` above does.
    r = reversed(items)
    total = 0
    for x in r:
        total += x
    return total


def test_max_ternary_nonempty() -> None:
    d: IDefinitionBase = ColumnDefinition()
    cells: list[UIElement] = [UIElement(Size(3, 0)), UIElement(Size(7, 0)), UIElement(Size(5, 0))]
    assert _max_size(d, cells) == 7


def test_max_ternary_empty() -> None:
    d: IDefinitionBase = ColumnDefinition()
    cells: list[UIElement] = []
    assert _max_size(d, cells) == 0


def test_bare_max_no_ternary_still_infers() -> None:
    # The exact minimal repro shape: no ternary at all, just `v = max(genexpr)` -- confirms the
    # gap was never specific to IfExp, only most visible through it.
    c: list[int] = [1, 5, 3]
    v = max((x for x in c))
    assert v == 5


def test_reversed_bare_call_infers_element_type() -> None:
    assert _first_of_reversed([1, 2, 3]) == 6


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_max_ternary_nonempty, test_max_ternary_nonempty.__name__)
    registry.add_test_method(test_max_ternary_empty, test_max_ternary_empty.__name__)
    registry.add_test_method(test_bare_max_no_ternary_still_infers, test_bare_max_no_ternary_still_infers.__name__)
    registry.add_test_method(
        test_reversed_bare_call_infers_element_type, test_reversed_bare_call_infers_element_type.__name__
    )

# natpy-test: kind=case expect=run
# summary: a guard clause whose test is a `BoolOp`/`Or` of a truthy/None check on a nullable
#   attribute and an unrelated disjunct (`if not self.__attr or <other>: return`) must still
#   narrow the attribute for the rest of the function -- De Morgan's law: the only way to fall
#   through without returning is for EVERY disjunct to be false, so `not self.__attr` being false
#   (i.e. `self.__attr` truthy/non-None) holds regardless of what the other disjunct(s) prove.
#   compute_narrowing_if_false previously had no `BoolOp` handling at all (only `Compare`/
#   `UnaryOp`), so this whole family of guard clauses never narrowed anything, even though the
#   equivalent single-condition `if not self.__attr: return` (attribute_guard_clause_narrowing.py)
#   already did. Reproduces a real game's image_brush.py::_prepare_image regression, which is
#   shaped exactly like `resolve` below (`if not self.image or self.image.get_size() == (0, 0):
#   return None`).
# exercises: nullability.md
from __future__ import annotations
from test_registry import ITestRegistry


class Surface:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value

    def get_size(self) -> int:
        return self.value


def consume(s: Surface) -> int:
    return s.value


class OrGuard:
    __image: Surface | None

    def __init__(self, image: Surface | None) -> None:
        self.__image = image

    # The exact image_brush.py shape: `not self.__image` (a UnaryOp-Not truthy check this
    # function already handles alone) `or`-ed with an unrelated Compare on the SAME attribute's
    # method result -- only the first disjunct's proof (self.__image is truthy/non-None once the
    # whole `or` is false) needs to survive into the rest of the function.
    def resolve(self) -> int:
        if not self.__image or self.__image.get_size() == 0:
            return -1
        return consume(self.__image)

    # Three-way `or` chain: the narrowing-bearing disjunct isn't the only one, and isn't first --
    # neither position nor the presence of additional, unrelated disjuncts should matter.
    def resolve_three_way(self, flag: bool) -> int:
        if flag or not self.__image or self.__image.get_size() == 0:
            return -1
        return consume(self.__image)

    # `is None` spelling (a Compare, not a UnaryOp-Not) as the narrowing-bearing disjunct.
    def resolve_is_none_disjunct(self) -> int:
        if self.__image is None or self.__image.get_size() == 0:
            return -1
        return consume(self.__image)


def test_or_guard_narrowed() -> None:
    g = OrGuard(Surface(5))
    assert g.resolve() == 5


def test_or_guard_short_circuits_on_none() -> None:
    g = OrGuard(None)
    assert g.resolve() == -1


def test_or_guard_short_circuits_on_other_disjunct() -> None:
    g = OrGuard(Surface(0))
    assert g.resolve() == -1


def test_or_guard_three_way_narrowed() -> None:
    g = OrGuard(Surface(7))
    assert g.resolve_three_way(False) == 7


def test_or_guard_three_way_short_circuits_on_flag() -> None:
    g = OrGuard(Surface(7))
    assert g.resolve_three_way(True) == -1


def test_or_guard_is_none_disjunct_narrowed() -> None:
    g = OrGuard(Surface(3))
    assert g.resolve_is_none_disjunct() == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_or_guard_narrowed, test_or_guard_narrowed.__name__)
    registry.add_test_method(test_or_guard_short_circuits_on_none, test_or_guard_short_circuits_on_none.__name__)
    registry.add_test_method(
        test_or_guard_short_circuits_on_other_disjunct, test_or_guard_short_circuits_on_other_disjunct.__name__
    )
    registry.add_test_method(test_or_guard_three_way_narrowed, test_or_guard_three_way_narrowed.__name__)
    registry.add_test_method(
        test_or_guard_three_way_short_circuits_on_flag, test_or_guard_three_way_short_circuits_on_flag.__name__
    )
    registry.add_test_method(
        test_or_guard_is_none_disjunct_narrowed, test_or_guard_is_none_disjunct_narrowed.__name__
    )

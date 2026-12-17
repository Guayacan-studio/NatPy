# natpy-test: kind=case expect=run
# summary: a ternary (`IfExp`) test recognized by checker.cpp's compute_narrowing
#   (a bare truthy name, `is not None`, or isinstance()) narrows the nullable
#   receiver in the ternary's true branch, mirroring an `if test:` statement's
#   own narrowing -- codegen has no block scope inside `cond ? a : b` to
#   declare the narrowed shadow into, so it lowers to an immediately-invoked
#   lambda instead, only when narrowing actually applies. A plain (non-
#   narrowing) ternary is unaffected.
# exercises: nullability.md §4
from __future__ import annotations
from test_registry import ITestRegistry


class Box:
    _w: int
    _h: int

    def __init__(self, w: int, h: int) -> None:
        self._w = w
        self._h = h

    def get_width(self) -> int:
        return self._w

    def get_height(self) -> int:
        return self._h


class Base:
    pass


class Derived(Base):
    x: int

    def __init__(self) -> None:
        self.x = 7


class Holder:
    min_width: int
    min_height: int

    def __init__(self) -> None:
        self.min_width = 0
        self.min_height = 0

    # Mirrors the real-game pattern (presentation_host_node.py's
    # _apply_image, ported off an explicit `if value is not None:` workaround
    # once this narrows): a bare truthy ternary test on a nullable receiver,
    # both branches assigned in one statement each.
    def apply(self, value: Box | None) -> None:
        self.min_width = value.get_width() if value else 0
        self.min_height = value.get_height() if value else 0


def bare_truthy_ternary(value: Box | None) -> int:
    return value.get_width() if value else -1


def is_not_none_ternary(value: Box | None) -> int:
    return value.get_width() if value is not None else -1


def isinstance_ternary(b: Base | None) -> int:
    return b.x if isinstance(b, Derived) else -1


def default_branch_ternary(value: Box | None) -> int:
    # The false/default branch itself, not the narrowed true branch.
    return -1 if value is None else value.get_width()


def plain_int_ternary(flag: int) -> int:
    # No nullable receiver involved: must stay the ordinary zero-cost `?:`.
    return 1 if flag else 2


def test_ternary_narrowing_real_pattern() -> None:
    h = Holder()
    h.apply(Box(3, 4))
    assert h.min_width == 3
    assert h.min_height == 4
    h.apply(None)
    assert h.min_width == 0
    assert h.min_height == 0


def test_ternary_narrowing_bare_truthy() -> None:
    assert bare_truthy_ternary(Box(5, 6)) == 5
    assert bare_truthy_ternary(None) == -1


def test_ternary_narrowing_is_not_none() -> None:
    assert is_not_none_ternary(Box(9, 1)) == 9
    assert is_not_none_ternary(None) == -1


def test_ternary_narrowing_isinstance() -> None:
    assert isinstance_ternary(Derived()) == 7
    assert isinstance_ternary(Base()) == -1
    assert isinstance_ternary(None) == -1


def test_ternary_narrowing_default_branch() -> None:
    assert default_branch_ternary(None) == -1
    assert default_branch_ternary(Box(11, 2)) == 11


def test_ternary_narrowing_plain_int_unaffected() -> None:
    assert plain_int_ternary(0) == 2
    assert plain_int_ternary(1) == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_ternary_narrowing_real_pattern, test_ternary_narrowing_real_pattern.__name__)
    registry.add_test_method(test_ternary_narrowing_bare_truthy, test_ternary_narrowing_bare_truthy.__name__)
    registry.add_test_method(test_ternary_narrowing_is_not_none, test_ternary_narrowing_is_not_none.__name__)
    registry.add_test_method(test_ternary_narrowing_isinstance, test_ternary_narrowing_isinstance.__name__)
    registry.add_test_method(test_ternary_narrowing_default_branch, test_ternary_narrowing_default_branch.__name__)
    registry.add_test_method(test_ternary_narrowing_plain_int_unaffected,
                              test_ternary_narrowing_plain_int_unaffected.__name__)

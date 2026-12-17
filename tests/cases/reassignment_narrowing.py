# natpy-test: kind=case expect=run
# summary: a nullable-declared local reassigned to a value whose static type has no None arm
#   narrows the same way `assert x is not None`/`if x is not None:` already does, without any
#   explicit narrowing condition -- mypy calls this "assignment narrowing".
# exercises: nullability.md
from __future__ import annotations
from test_registry import ITestRegistry


class Widget:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


class Holder:
    __cached: Widget | None

    def __init__(self) -> None:
        self.__cached = None

    def get(self) -> Widget:
        w: Widget | None = self.__cached
        if w is not None:
            return w

        w = Widget(42)          # removes the None arm: `w` is narrowed from here on
        self.__cached = w
        return w                # no `is not None` check needed: `w` was just reassigned non-null


def require_widget(w: Widget) -> int:
    return w.value


def pass_reassigned_local_to_non_nullable_param(maybe: Widget | None) -> int:
    w: Widget | None = maybe
    w = Widget(7)                # reassignment-narrows `w`
    return require_widget(w)     # passing a narrowed local where a non-nullable param is expected


def narrow_survives_second_reassignment(maybe: Widget | None) -> int:
    w: Widget | None = maybe
    w = Widget(1)
    w = Widget(2)                # re-narrow: must reflect the SECOND value, not a stale shadow
    return w.value


def test_reassignment_narrowing_return() -> None:
    h = Holder()
    got = h.get()
    assert got.value == 42
    got_again = h.get()          # second call: __cached is already set, takes the early-return path
    assert got_again.value == 42


def test_reassignment_narrowing_call_argument() -> None:
    assert pass_reassigned_local_to_non_nullable_param(None) == 7
    assert pass_reassigned_local_to_non_nullable_param(Widget(99)) == 7


def test_reassignment_narrowing_repeated() -> None:
    assert narrow_survives_second_reassignment(None) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_reassignment_narrowing_return, test_reassignment_narrowing_return.__name__)
    registry.add_test_method(
        test_reassignment_narrowing_call_argument, test_reassignment_narrowing_call_argument.__name__
    )
    registry.add_test_method(test_reassignment_narrowing_repeated, test_reassignment_narrowing_repeated.__name__)

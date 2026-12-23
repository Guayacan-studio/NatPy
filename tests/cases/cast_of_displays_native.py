# natpy-test: kind=native-only expect=run
# summary: a display is built as the type it is cast to. kind=native-only because the oracle's checked `cast` runs
#   isinstance(), which takes no parameterized generic
from __future__ import annotations

from collections.abc import Sequence
from typing import cast

from test_registry import ITestRegistry


def empty_of[T](a: T) -> tuple[T, ...]:
    return cast(tuple[T, ...], ()) if a is None else cast(tuple[T, ...], (a, a))


def test_cast_of_tuple_displays() -> None:
    assert len(cast(tuple[int, ...], ())) == 0 and len(cast(Sequence[str], ())) == 0
    assert repr(cast(tuple[str | None, ...], ("a", None))) == "('a', None)"
    assert repr(empty_of(3)) == "(3, 3)"


def test_cast_of_other_displays() -> None:
    xs = cast(list[int | None], [None])
    xs.append(3)
    assert xs == [None, 3] and len(cast(dict[str, int], {})) == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_cast_of_tuple_displays, test_cast_of_tuple_displays.__name__)
    registry.add_test_method(test_cast_of_other_displays, test_cast_of_other_displays.__name__)

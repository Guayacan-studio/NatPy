# natpy-test: kind=native-only expect=run
# summary: a display is built as the type it is cast to. kind=native-only because the oracle's checked `cast` runs
#   isinstance(), which takes no parameterized generic
from __future__ import annotations

from collections.abc import Sequence
from typing import cast


def empty_of[T](a: T) -> tuple[T, ...]:
    return cast(tuple[T, ...], ())


def test_cast_of_tuple_displays() -> None:
    assert len(cast(tuple[int, ...], ())) == 0 and len(cast(Sequence[str], ())) == 0
    assert repr(empty_of(3)) == "()"


def test_cast_of_other_displays() -> None:
    xs = cast(list[int | None], [None])
    xs.append(3)
    assert xs == [None, 3] and len(cast(dict[str, int], {})) == 0


def __main__() -> int:
    test_cast_of_tuple_displays()
    test_cast_of_other_displays()
    return 0

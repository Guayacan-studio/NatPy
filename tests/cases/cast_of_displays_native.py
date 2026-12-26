# natpy-test: kind=native-only expect=run
# summary: a display is built as the type it is cast to. kind=native-only because the oracle's checked `cast` runs
#   isinstance(), which takes no parameterized generic
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Sequence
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


def ident[T](x: T) -> T:
    return x


def squares(n: int) -> Iterator[int]:
    for i in range(n):
        yield i * i


def through[T](x: T) -> T:
    return cast(Callable[[T], T], ident)(x)


def test_cast_of_values_a_slot_takes() -> None:
    assert repr(cast(tuple[int, ...], (1, 2))) == "(1, 2)" and through(3) == 3 and through("a") == "a"
    some = len(repr(through(1))) == 1
    assert list(cast(Iterator[int], ((i * i for i in range(3)) if some else iter((4, 5))))) == [0, 1, 4]
    assert list(cast(Iterable[int], squares(3))) == [0, 1, 4]


def __main__() -> int:
    test_cast_of_values_a_slot_takes()
    test_cast_of_tuple_displays()
    test_cast_of_other_displays()
    return 0

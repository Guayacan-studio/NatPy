# natpy-test: kind=error expect=error error-stage=check
# summary: isinstance() against a bare typing.Sequence with no type argument
#          is rejected -- Sequence[T]/Iterable[T]/Iterator[T]/Mapping[K, V]
#          are real, monomorphized generic interfaces (generics.md), so a
#          bare reference is not meaningful in a monomorphized world, the
#          same documented rule generics.md states for a user-defined
#          generic class (`isinstance(x, Box)` bare).
# expect-error: isinstance() against bare generic class 'Sequence' is not meaningful in a monomorphized world
# expect-error: isinstance() against bare generic class 'Box' is not meaningful in a monomorphized world
# expect-error: isinstance() against 'Level' is not available
from __future__ import annotations

from enum import IntEnum
from typing import Sequence

nums: list[int] = [1, 2, 3]


class Box[T]:
    def __init__(self) -> None:
        pass


class Level(IntEnum):
    LOW = 1


def kinds(o: object) -> bool:
    return isinstance(o, (int, Box)) or isinstance(o, (str, Level))


def __main__() -> int:
    assert isinstance(nums, Sequence)
    return 0

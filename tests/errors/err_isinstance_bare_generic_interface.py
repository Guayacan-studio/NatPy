# natpy-test: kind=error expect=error error-stage=check
# summary: isinstance() against a bare typing.Sequence with no type argument
#          is rejected -- Sequence[T]/Iterable[T]/Iterator[T]/Mapping[K, V]
#          are real, monomorphized generic interfaces (generics.md), so a
#          bare reference is not meaningful in a monomorphized world, the
#          same documented rule generics.md states for a user-defined
#          generic class (`isinstance(x, Box)` bare).
# expect-error: not meaningful in a monomorphized world
from __future__ import annotations

from typing import Sequence

nums: list[int] = [1, 2, 3]

def __main__() -> int:
    assert isinstance(nums, Sequence)
    return 0

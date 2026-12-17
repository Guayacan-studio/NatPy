# natpy-test: kind=error expect=error error-stage=check
# summary: a closure created in a loop that captures a name the loop rebinds would see a later iteration's value in CPython (late binding) but its creation-time value under by-value capture -- rejected, in a for loop, a comprehension or as a nested def; a `key=` function, consumed on the spot, is fine
# expect-error: lambda captures 'i', which its enclosing loop rebinds
from __future__ import annotations

from collections.abc import Callable


def sorted_by_offset(rows: list[list[int]]) -> list[list[int]]:
    out: list[list[int]] = []
    for offset in range(2):
        out.append(sorted(rows[offset], key=lambda v: (v + offset) % 3))
    return out


def adders() -> list[Callable[[int], int]]:
    fs: list[Callable[[int], int]] = []
    for i in range(3):
        fs.append(lambda x: x + i)
    return fs


def __main__() -> int:
    print(sorted_by_offset([[3, 1, 2], [5, 4]]))
    return adders()[0](10)

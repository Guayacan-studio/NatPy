from __future__ import annotations

import names
from names import len, ord


def bump(xs: list[int]) -> int:
    xs.append(1)
    return 3


def __main__() -> int:
    xs = [1, 2]
    assert (xs[0] + len() + bump(xs), (xs[1], len(), bump(xs)), names.len() + bump(xs)) == (11, (2, 7, 3), 10)
    assert [xs[i] for i in range(ord("a", 2))] == [1, 2] and [xs[len() - 6]] == [2]
    return 0

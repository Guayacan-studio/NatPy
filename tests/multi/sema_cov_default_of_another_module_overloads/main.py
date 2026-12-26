from __future__ import annotations

from lib import computed, fun, inverted, member, negated, thing


def __main__() -> int:
    n = inverted(1, n=2)
    n += negated(1, n=2)
    n += thing(1, n=2)
    n += fun(1, n=2)
    return n + len(computed(1, n=2) + member(1, n=2) + member("a", n=2))

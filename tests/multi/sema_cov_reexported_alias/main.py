from __future__ import annotations

import relay
import shapes


def total(p: relay.Pair[int], q: shapes.Pair[int], r: relay.Box[int]) -> int:
    return p[0] + p[1] + q[0] + q[1] + r.v


def shout(name: shapes.Name) -> str:
    return name.upper()


def __main__() -> int:
    print(total((1, 2), (3, 4), shapes.Box[int](5)), shout("a"))
    return 0

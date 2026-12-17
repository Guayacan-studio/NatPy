from __future__ import annotations

from ticks import Box, Ticks, tag


def __main__() -> int:
    a = Ticks(150)
    b = Ticks(600)
    r: float = a / b
    print(r)
    print((b / 4).us)
    print((b / 2.5).us)
    print((2 * a).us)
    print((0.5 * b).us)
    print(tag(4))
    print(tag("ab"))
    box = Box()
    print(box.put(4))
    print(box.put("x"))
    return 0

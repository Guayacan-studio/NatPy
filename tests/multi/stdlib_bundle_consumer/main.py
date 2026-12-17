from __future__ import annotations

import math
from collections import OrderedDict


class MyErr(Exception):
    pass


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


def risky(n: int) -> int:
    if n > 2:
        raise MyErr("too big")
    return n


def __main__() -> int:
    xs = sorted([3, 1, 2], reverse=True)
    assert xs == [3, 2, 1]
    caught = False
    try:
        risky(len(xs))
    except MyErr as e:
        caught = isinstance(e, Exception)
    assert caught
    d: dict[str, int] = {"a": 1, "b": 2}
    assert max(d.values()) == 2 and abs(-2) == 2
    assert "a,b".split(",") == ["a", "b"] and list(range(3)) == [0, 1, 2]
    assert Box[str]("hi").v == "hi"
    assert math.sqrt(16.0) == 4.0
    o: OrderedDict[str, int] = OrderedDict()
    o["z"] = 1
    assert len(o) == 1
    print("ok")
    return 0

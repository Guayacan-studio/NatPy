from __future__ import annotations

import shapes
from rounds import Counter, Round
from shapes import Holder, Mark, Shape


class Oval(Round):
    def scale(self, n: object, by: int = 3, *rest: int) -> str:
        return f"oval {n} {by} {len(rest)} " + super().scale(7)


class Words(Counter[str]):
    def put(self, x: str, times: int = 2, end: str = "!") -> str:
        return f"{x}{times}{end} " + super().put(x, 5)


def __main__() -> int:
    for s in [Shape(), Round(), Oval()]:
        base: Shape = s
        print(base.scale(1), base.tag(Mark()), base.tag(shapes.Mark(), k=9))
    r: Round = Oval()
    print(r.scale(2), r.scale(2, 8), r.tag(None, j="z"), Oval().scale("n", 1, 2, 3))
    h: Holder[str] = Words()
    c: Counter[str] = Words()
    print(h.put("a"), c.put("b", 6), Words().put("c", end="?"))
    return 0

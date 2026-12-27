from __future__ import annotations
from lib import G, count, fn, pick
import lib


class H(G[int]):
    def __init__(self) -> None:
        super().__init__(5, z=1)

    def k(self) -> str:
        return super().m(z=2) + self.m(z=3)


class J[Q](G[Q]):
    def k(self) -> str:
        return super().m(z=2) + self.m(z=3) + fn(self.v, z=4) + str(count(self.v, n=2))


def __main__() -> int:
    print(
        count(1, n=2),
        count("a"),
        H().k(),
        J("j").k(),
        J(1.5).k(),
        fn(1),
        fn("a", z=3),
        lib.fn(2, z=1),
        lib.G(3).m(z=1),
        pick(1, n=2),
    )
    return 0

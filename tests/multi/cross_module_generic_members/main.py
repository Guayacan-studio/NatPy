from __future__ import annotations
import defs
from defs import CycleError, Keyed, Store, Comp, P, read


class Mine(Comp):
    s: Store[Mine] | None = None


class K:
    key: str = "k"


class K2:
    @property
    def key(self) -> str:
        return "k2"


def both[T: Keyed](x: T) -> str:
    return x.key + read(x)


class SubP(P[int]):
    pass


def __main__() -> int:
    for i in range(2):
        try:
            if i == 0:
                raise CycleError(["a"])
            raise defs.CycleError([1])
        except defs.CycleError as e:
            print("q", e)
            print(isinstance(e, Exception))
    try:
        raise CycleError(["a"])
    except (CycleError, KeyError) as e2:
        print(e2)
    m = Mine()
    m.s = Store()
    print(m.s.lists().n, both(K()), both(K2()))
    print((P(1).many() >> P("x")).many().v, SubP(4).many().v, (SubP(4) >> SubP(5)).v)
    return 0

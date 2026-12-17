from __future__ import annotations
import geo
import geo as g

class Holder:
    tri: geo.Tri
    names: g.Names
    def __init__(self, t: geo.Tri) -> None:
        self.tri = t
        self.names = ["a"]

def mk(a: geo.Num) -> geo.Pair:
    return (geo.V(a, a), geo.V(a + 1, a + 1))

def tri() -> g.Tri:
    return (geo.V(0.0, 0.0), geo.V(1.0, 0.0), geo.V(0.0, 1.0))

def first(ps: list[geo.Pair]) -> geo.Pair | None:
    return ps[0] if ps else None

def __main__() -> int:
    ps: list[geo.Pair] = [mk(1.0), mk(0.0)]
    ps.sort(key=lambda p: p[0].x)
    print(ps[0], geo.mid(ps[1]))
    t: geo.Tri = tri()
    d: dict[geo.Pair, int] = {mk(2.0): 5}
    print(t[2], d[mk(2.0)])
    q: geo.Pair | None = None
    print(q)
    q = mk(3.0)
    print(q, first(ps), first([]))
    h = Holder(t)
    print(h.tri[1], h.names)
    b: geo.Box[int] = [1, 2]
    print(b, b[0] + 1)
    return 0

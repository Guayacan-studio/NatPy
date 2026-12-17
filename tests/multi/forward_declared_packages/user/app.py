from __future__ import annotations
from facade import Core
from pkg.sub.leaf import build, Leaf
import pkg.sub.leaf as lf


def go() -> int:
    l = build(3)
    x = l.take(l.core)
    y = lf.build(4)
    z = Core(2)
    return x.get() + y.core.get() + l.take(z).get()

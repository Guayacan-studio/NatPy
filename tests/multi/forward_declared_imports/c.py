# Entry module, two imports away from `a`: it builds, passes and destroys `Ref`s of a's classes through b's API,
# and only names `a` for the kinds of class b has to keep fully included.
from __future__ import annotations
from a import X, Pt, Color, Rec
from b import Holder, Counter, make, pick, shared
from b_list import ListHolder
from b_value import Mover
from b_enum import Painter
from b_dataclass import Labeler
from b_generic import Boxed
from b_base import Wrapped, Rig, SubHolder
from b_default import bump_or, Defaulted
from b_typeof import describe


class Mine(Holder):
    mark: int

    def __init__(self) -> None:
        h = make(1000)
        super().__init__(h.get())
        self.mark = 3


def __main__() -> int:
    h = make(3)
    x = h.get()
    assert x.bump() == 4
    h.set_maybe(None)
    y = pick(h, None)
    assert y.bump() == 5
    h.set_maybe(y)
    assert h.total() == 6 + 7
    assert h.make_z().inc() == 1
    assert Counter().feed(None) == 0
    assert Counter().feed(x) == 8
    assert shared.bump() == 101
    assert h.take(Rig()) == 100

    lh = ListHolder()
    lh.add(x)
    assert lh.total() == 9

    # A class declared here that derives one whose constructor and destructor are out of line.
    m = Mine()
    assert m.mark == 3
    assert m.get().bump() == 1001
    assert m.total() == 1002
    sh = SubHolder(x, 9)
    assert sh.total() == 10 + 9

    w = Wrapped(1)
    assert w.bump() == 1 + 1 + 5

    # Runtime type info of classes with a forward-declared field (Holder's own `__natpy_ti__` is defined out of line
    # next to its constructor): isinstance across the module boundary, from a subclass declared here and in b.
    objs: list[object] = [h, m, sh, w, x, Rig()]
    assert isinstance(objs[0], Holder) and not isinstance(objs[0], Mine)
    assert isinstance(objs[1], Holder) and isinstance(objs[1], Mine)
    assert isinstance(objs[2], Holder) and isinstance(objs[2], SubHolder) and not isinstance(objs[2], Mine)
    assert isinstance(objs[3], X) and isinstance(objs[3], Wrapped) and not isinstance(objs[3], Holder)
    assert isinstance(objs[4], X) and not isinstance(objs[4], Wrapped)
    assert not isinstance(objs[5], X) and isinstance(objs[5], Rig)

    assert Mover(x).shift(Pt(1, 2)).x == 1 + 11
    assert Painter(x).paint(Color.RED) == 1 + 12
    assert Labeler(x).label(Rec(5)) == 5 + 13
    assert Boxed(x).unbox().bump() == 3 + 11
    assert bump_or() == -1
    assert bump_or(x) == 3 + 12
    assert Defaulted().use() == -1
    assert describe(X) == 7
    return 0

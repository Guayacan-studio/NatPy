from __future__ import annotations

from shapes import Box, Holder, IntRecord, Pair, Record, describe, generic, header, spelled


def local_fill(a: int = 1, b: int = 2 + 3, c: bytes = b"x" + b"y", d: int = 0) -> str:
    return str(a) + str(b) + c.decode("ascii") + str(d)


class LocalBox[T](Box[T]):
    def put(self, x: T, pair: Pair[T] = Pair(None, 7), items: list[T] = [], last: int = 1) -> int:
        return super().put(x, last=last) + 10000


class IntBox(Box[int]):
    pass


class IntRecordChild(IntRecord):
    pass


def __main__() -> int:
    assert describe(last=9) == "\x01z|n|2|-5|-1.5|True|40|22|1|1|0|3|9"
    assert describe(b"q", last=4) == "q|n|2|-5|-1.5|True|40|22|1|1|0|3|4"
    assert header(width=3) == b"NP\x00NP\x00NP\x00."
    assert header(pad=b"!") == b"NP\x00NP\x00!"
    assert header() == b"NP\x00NP\x00."
    h = Holder(count=3)
    assert h.label == "h3" and h.payload == b"\x07\x07\x07"
    assert Holder("k", count=2).payload == b"\x07\x07"
    assert local_fill(d=9) == "15xy9"
    assert local_fill(1, d=3) == "15xy3"
    assert spelled(9, last=4) == "9 6 2 cm Color.RED 3 2.5 True 0 0 4"
    assert generic(5, last=2) == 716 and generic(5, last=3) == 727
    assert Box[int]().fill(5, last=2) == 712
    assert Box[int]().put(3, last=4) == 714
    assert LocalBox[int]().put(8, last=5) == 10725
    assert IntBox().put(1, last=3) == 733 and IntBox().fill(1, last=2) == 722
    r = Record[str]("s", n=3)
    assert (r.box.n, r.xs, len(r.table["a"]), len(r.seq), r.n) == (9, [], 0, 0, 3)
    i = IntRecord(4, e=2)
    assert (i.x, i.box.n, i.xs, i.table["a"], len(i.seq), i.n, i.e, i.names) == (4, 9, [], [], 0, 40, 2, ["q"])
    assert IntRecordChild(4, names=[]).names == []
    return 0

from __future__ import annotations

import array as stdarray
import copy
import dataclasses
from array import array as StdArray
from dataclasses import dataclass

from helpers import array, asdict, astuple, deepcopy, local_array_use


@dataclass
class Point:
    x: int
    y: int


def __main__() -> int:
    # User functions/classes that share an intrinsic's name are ordinary symbols.
    assert array("i", 3) == "i*3"
    assert asdict(5) == 50
    assert deepcopy("ab") == "abab"
    assert astuple("t").describe() == "astuple:t"
    assert local_array_use() == "h*2"

    # The stdlib symbols, reached by attribute form and by alias.
    a = stdarray.array("i", [1, 2, 3])
    b = StdArray("d", [1, 2])
    assert a.tolist() == [1, 2, 3]
    assert b.tolist() == [1.0, 2.0]
    assert a.itemsize == 4 and b.itemsize == 8
    c = stdarray.array("B")
    c.append(255)
    assert c[0] == 255

    p = Point(1, 2)
    d = dataclasses.asdict(p)
    assert len(d) == 2
    t = dataclasses.astuple(p)
    assert t[0] == 1 and t[1] == 2
    q = copy.deepcopy(p)
    q.x = 9
    assert p.x == 1
    assert dataclasses.is_dataclass(p)
    return 0

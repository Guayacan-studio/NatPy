from __future__ import annotations

import copy as cp
import dataclasses as dc
from array import array as array_type
from copy import deepcopy as array
from copy import deepcopy as dcopy
from dataclasses import asdict as ad
from dataclasses import dataclass
from typing import Callable

import facade
from facade import as_dict, deepcopy, make_array


@dataclass
class Point:
    x: int
    y: int


def own_fn(n: int) -> int:
    return n + 100


# Module variable shadowing the intrinsic name `replace`.
replace: Callable[[int], int] = own_fn


def shadowed_param(asdict: Callable[[int], int], n: int) -> int:
    return asdict(n)


def shadowed_local(n: int) -> int:
    astuple: Callable[[int], int] = lambda v: v * 3
    return astuple(n)


def __main__() -> int:
    p = Point(1, 2)

    # Module alias spellings.
    q = cp.deepcopy(p)
    q.x = 10
    assert p.x == 1 and q.x == 10
    assert dc.is_dataclass(p)
    assert len(dc.asdict(p)) == 2
    t = dc.astuple(p)
    assert t[0] == 1 and t[1] == 2

    # dataclasses.replace attribute form, with and without an alias.
    r = dc.replace(p, x=5)
    assert r.x == 5 and r.y == 2 and p.x == 1

    # Name aliases; `array` is deepcopy's alias here, not array.array.
    s = dcopy(p)
    s.y = 7
    assert p.y == 2
    u = array(p)
    u.x = 99
    assert p.x == 1
    assert len(ad(p)) == 2

    # The real array type keeps working under its own alias.
    arr = array_type("i", [1, 2, 3])
    assert arr.tolist() == [1, 2, 3]

    # Re-export through a user module, by from-import and by attribute.
    v = deepcopy(p)
    v.x = 3
    assert p.x == 1
    assert len(as_dict(p)) == 2
    w = facade.deepcopy(p)
    w.x = 4
    assert p.x == 1
    assert make_array("d", [1, 2]).tolist() == [1.0, 2.0]
    assert facade.make_array("B", [7]).tolist() == [7]

    # A module variable, parameter and local shadow the intrinsic names.
    assert replace(1) == 101
    assert shadowed_param(lambda n: n - 1, 10) == 9
    assert shadowed_local(4) == 12
    return 0

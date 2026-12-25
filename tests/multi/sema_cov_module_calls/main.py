# Entry module of `sema_cov_module_calls`: every call here is resolved in another module.
from __future__ import annotations

import functools
import math as abs
import shapes
import shapes as sh
from functools import partial
from pkg.user import use
from shapes import add as plus, cube, first, handler, table


def test_functions_and_variables() -> None:
    assert shapes.add(1, 2) == 3 and sh.add(b=1, a=2) == 3 and plus(3, 4) == 7
    assert shapes.first([5]) == 5
    assert first(["a"]) == "a"
    assert shapes.table["add"](1, 2) == 3 and table["add"](2, 2) == 4
    assert shapes.handler(1, 1) == 2 and handler(2, 3) == 5


def test_generic_classes() -> None:
    assert shapes.Box[int](5).v == 5 and sh.Box("a").v == "a"
    assert shapes.Box[int].make(6).v == 6 and sh.Box[str].zero() == 0


def test_partial() -> None:
    assert partial(shapes.add, 1)(2) == 3
    assert functools.partial(plus, 5)(1) == 6
    assert partial(sh.handler, 1)(1) == 2


def test_caches() -> None:
    cube(2)
    shapes.cube(2)
    assert shapes.cube.cache_info().hits == 1
    assert cube.cache_info().misses == 1
    cube.cache_clear()
    assert sh.cube.cache_info().hits == 0
    n = shapes.Named("ab")
    assert n.twice() == "abab" and shapes.Named.twice.cache_info().misses == 1


def test_names_that_hide_others() -> None:
    assert use() == 103
    assert abs.sqrt(9.0) == 3.0


def __main__() -> int:
    test_functions_and_variables()
    test_generic_classes()
    test_partial()
    test_caches()
    test_names_that_hide_others()
    print("ok")
    return 0

# natpy-test: kind=case expect=run
# summary: refcount-elision Phase 2 (move insertion) -- std::move at a true
#   last use into an ownership sink is observationally transparent: values are
#   unchanged, a non-last use is never moved-from, and an observable __del__
#   still fires exactly once when the owning frame exits (checked with a
#   blocking sgcl collect so it holds on the default backend too).
# exercises: refcount-elision.md, memory-model.md, dunder-methods.md §1

from __future__ import annotations
from collections.abc import Callable
from test_registry import ITestRegistry
from natpy import __emit_cpp__


class Node:
    val: int

    def __init__(self, v: int) -> None:
        self.val = v

    def bump(self) -> None:
        self.val = self.val + 1


# ---- move shapes produce the right values ----

def pick(a: Node, b: Node, flag: bool) -> Node:
    c = a            # AssignRHS at the last use of `a` -> move
    if flag:
        c = b        # AssignRHS at the last use of `b` -> move-assign
    return c         # ReturnValue at the last use of `c` -> move


def relay(n: Node) -> Node:
    return n         # ReturnValue at the last use of a parameter -> move


def sum_first_two(xs: list[Node]) -> int:
    total = 0
    for it in xs:
        total = total + it.val
    return total


def test_move_values_unchanged() -> None:
    a = Node(10)
    b = Node(20)
    assert pick(a, b, False).val == 10
    a2 = Node(1)
    b2 = Node(2)
    assert pick(a2, b2, True).val == 2
    assert relay(Node(7)).val == 7
    # `xs` built here, `n`/`m` used again after -> the literal must copy them,
    # not move.
    n = Node(3)
    m = Node(4)
    xs = [n, m]
    assert sum_first_two(xs) == 7
    assert n.val == 3 and m.val == 4


# ---- a non-last use is never moved-from ----

def test_alias_non_last_use_intact() -> None:
    a = Node(100)
    b = a               # `a` read here is NOT its last use -> copy, not move
    b.bump()            # mutate the shared object through the alias
    assert a.val == 101  # `a` still refers to the same live object
    c = a               # now `a`'s last use -> move is fine
    assert c.val == 101


# ---- an observable __del__ still fires exactly once, at frame exit ----

_del_count: list[int] = []


class Res:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        _del_count.append(1)


def _force_collect() -> None:
    # Default (SGCL) backend runs destructors later, off-thread; a blocking
    # collection makes Res.__del__ observable right after. No-op under
    # --no-gc (already synchronous). Same macro natpy_rt/object.h branches on.
    __emit_cpp__("#if !defined(NATPY_RT_NO_GC)\n    sgcl::collector::force_collect(true);\n#endif")


def move_out_and_drop(tag: str) -> None:
    # A parameter moved out of `hand_off`, the result renamed, then dropped --
    # every hop is a Phase 2 move site; the object must still be destroyed
    # once, here, when this frame's locals die.
    def hand_off(r: Res) -> Res:
        return r
    q = hand_off(Res(tag))
    p = q
    assert p.tag == tag


def test_observable_dtor_fires_once() -> None:
    before = len(_del_count)
    move_out_and_drop("res-a")
    _force_collect()
    assert len(_del_count) == before + 1     # destroyed exactly once, at frame exit
    move_out_and_drop("res-b")
    _force_collect()
    assert len(_del_count) == before + 2


def kept(into: list[list[str]], xs: list[str]) -> list[str]:
    into.append(xs)
    return xs


def size_plus_one(xs: list[str]) -> int:
    return len(xs) + 1


def called_per_item(fs: list[Callable[[list[str]], int]]) -> list[int]:
    xs = ["5", "6"]
    return [f(xs) for f in fs]


def test_a_comprehension_reads_its_names_for_every_item() -> None:
    xs = ["5", "6"]
    into: list[list[str]] = []
    sizes = [len(kept(into, xs)) for _ in range(3)]
    assert sizes == [2, 2, 2] and into[2] == ["5", "6"]
    assert called_per_item([size_plus_one, size_plus_one]) == [3, 3]
    shared = ["z"]
    rows = {i: kept(into, shared) for i in range(3)}
    assert rows[2] == ["z"] and rows[0] is rows[2]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_move_values_unchanged, test_move_values_unchanged.__name__)
    registry.add_test_method(test_alias_non_last_use_intact, test_alias_non_last_use_intact.__name__)
    registry.add_test_method(test_observable_dtor_fires_once, test_observable_dtor_fires_once.__name__)
    registry.add_test_method(test_a_comprehension_reads_its_names_for_every_item,
                             test_a_comprehension_reads_its_names_for_every_item.__name__)

# natpy-test: kind=case expect=run
# summary: a reference parameter the body rebinds in any form -- `p = b`, `p = None`, in a branch, a loop, a `try`,
#   a `for` / `with ... as` target, a tuple swap, `p = q = b`, `p += b`, `p = p`, before a lambda captures it, in a
#   method or a generator -- is an owning parameter, called with temporaries, locals, through a Callable variable and
#   a bound method; a parameter that is only read stays borrowed. Also `a = b = value` evaluates `value` once (one
#   object, bound to every target). Values and `__del__` order match CPython: a temporary argument dies when the
#   parameter is rebound, never while still in use.
# exercises: 04-compiler-internals/refcount-elision.md, 03-semantics/control-flow.md, 01-type-system/memory-model.md

from __future__ import annotations
from typing import Callable, Iterator
from test_registry import ITestRegistry
from natpy import __emit_cpp__

_log: list[str] = []


def _force_collect() -> None:
    __emit_cpp__("#if !defined(NATPY_RT_NO_GC)\n    sgcl::collector::force_collect(true);\n#endif")


def _dead(tag: str) -> bool:
    _force_collect()
    return _log.count("del " + tag) == 1


class Box:
    tag: str
    nxt: Box | None

    def __init__(self, tag: str, nxt: Box | None = None) -> None:
        self.tag = tag
        self.nxt = nxt

    def __del__(self) -> None:
        _log.append("del " + self.tag)

    def __add__(self, other: Box) -> Box:
        return Box(self.tag + other.tag)


class Ctx:
    box: Box

    def __init__(self, tag: str) -> None:
        self.box = Box(tag)

    def __enter__(self) -> Box:
        return self.box

    def __exit__(self, a: object | None, b: object | None, c: object | None) -> bool:
        return False


def rebind(p: Box, b: Box) -> str:
    p = b
    _log.append("rebound")
    return p.tag


def rebind_none(p: Box | None) -> bool:
    p = None
    return p is None


def in_branch(p: Box, b: Box, c: bool) -> str:
    if c:
        p = b
    return p.tag


def walk(p: Box) -> str:
    out = p.tag
    while p.nxt is not None:
        p = p.nxt
        out += p.tag
    return out


def in_try(p: Box, b: Box) -> str:
    try:
        if b.tag == "bad":
            raise ValueError("bad")
        p = b
    except ValueError:
        pass
    return p.tag


def for_target(p: Box, items: list[Box]) -> str:
    out = p.tag
    for p in items:
        out += p.tag
    return out + p.tag


def with_target(p: Box) -> str:
    out = p.tag
    with Ctx("w") as p:
        out += p.tag
    return out + p.tag


def swap(p: Box, q: Box) -> str:
    p, q = q, p
    return p.tag + q.tag


def chained(p: Box, q: Box, b: Box) -> str:
    p = q = b
    return p.tag + q.tag + str(p is q)


def augmented(p: Box, b: Box) -> str:
    p += b
    return p.tag


def self_assign(p: Box) -> str:
    p = p
    return p.tag


def captured(p: Box, b: Box) -> str:
    p = b
    f = lambda: p.tag
    return f()


def generator(p: Box, b: Box) -> Iterator[str]:
    yield p.tag
    p = b
    yield p.tag


def only_read(p: Box, b: Box) -> str:   # never rebound: stays a borrowed `Box*`
    return p.tag + b.tag


def list_rebind(xs: list[int]) -> int:
    xs = [1, 2, 3]
    return len(xs)


class Picker:
    other: Box

    def __init__(self) -> None:
        self.other = Box("o")

    def pick(self, p: Box) -> str:
        p = self.other
        return p.tag


def local_chain() -> str:
    a = b = Box("c")                        # one object, both names
    return a.tag + b.tag + str(a is b)


def chain_last_use() -> str:
    x = Box("l")
    a = b = x                               # `x`'s last use: moved once, not once per target
    return a.tag + b.tag


def chain_fields(p: Picker) -> bool:
    x = Box("e")
    p.other = q = x
    return p.other is q


def test_rebound_parameters() -> None:
    _log.clear()
    assert rebind(Box("t1"), Box("t2")) == "t2"
    keep = Box("k")
    assert rebind(keep, Box("t3")) == "t3" and keep.tag == "k"
    assert rebind_none(Box("n0"))
    assert in_branch(Box("a1"), Box("b1"), True) == "b1" and in_branch(Box("a2"), Box("b2"), False) == "a2"
    assert walk(Box("1", Box("2", Box("3")))) == "123"
    assert in_try(Box("x1"), Box("y1")) == "y1" and in_try(Box("x2"), Box("bad")) == "x2"
    assert for_target(Box("f"), [Box("g"), Box("h")]) == "fghh"
    assert with_target(Box("v")) == "vww"
    assert swap(Box("p1"), Box("q1")) == "q1p1"
    assert chained(Box("p2"), Box("q2"), Box("z")) == "zzTrue"
    assert augmented(Box("m"), Box("n")) == "mn"
    assert self_assign(Box("s")) == "s"
    assert captured(Box("c1"), Box("c2")) == "c2"
    assert list(generator(Box("g1"), Box("g2"))) == ["g1", "g2"]
    assert only_read(Box("r1"), Box("r2")) == "r1r2"
    keep_list = [9]
    assert list_rebind(keep_list) == 3 and keep_list == [9]
    # every temporary argument and every value built inside dies exactly once; the caller's own `keep` does not
    for tag in ("t1", "t2", "t3", "n0", "a1", "b1", "a2", "b2", "1", "2", "3", "x1", "y1", "x2", "bad", "f", "g",
                "h", "v", "w", "p1", "q1", "p2", "q2", "z", "m", "n", "mn", "s", "c1", "c2", "g1", "g2", "r1", "r2"):
        assert _dead(tag), tag
    assert "del k" not in _log


def test_calls_through_values() -> None:
    _log.clear()
    f: Callable[[Box, Box, bool], str] = in_branch
    assert f(Box("a"), Box("b"), True) == "b"
    picker = Picker()
    bound: Callable[[Box], str] = picker.pick
    assert bound(Box("x")) == "o" and picker.pick(Box("y")) == "o"
    assert _dead("x") and _dead("y")
    assert local_chain() == "ccTrue" and _dead("c")
    assert chain_last_use() == "ll" and _dead("l")
    assert chain_fields(picker) and picker.other.tag == "e"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_rebound_parameters, test_rebound_parameters.__name__)
    registry.add_test_method(test_calls_through_values, test_calls_through_values.__name__)

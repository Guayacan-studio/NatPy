# natpy-test: kind=case expect=run
# summary: a walrus that rebinds a name the same statement already evaluated keeps the old object alive until the
#   statement's expression ends, as CPython's bound method / evaluation stack does -- `cur.merge(cur := b)` on a
#   plain local, a parameter, a module global and a narrowed `T | None` local, the base of `h.part.merge((h := g).part)`
#   and of `parts[0].merge((parts := [b])[0])`, a walrus inside a comprehension argument, a `@value_type` receiver,
#   a borrowed argument read before the walrus, a Callable local called
#   with an argument that rebinds it, and augmented assignments whose right-hand side rebinds the target or its
#   receiver; under --no-gc a premature release shows as a `__del__` logged before the call that still uses it
# exercises: 03-semantics/control-flow.md, 04-compiler-internals/refcount-elision.md, 01-type-system/memory-model.md

from __future__ import annotations
from dataclasses import dataclass
from typing import Callable
from test_registry import ITestRegistry
from natpy import __emit_cpp__, value_type

_log: list[str] = []


def _force_collect() -> None:
    # The default (SGCL) backend finalizes later, off-thread; a blocking collection makes `__del__` observable.
    # No-op under --no-gc, where a release that reaches zero finalizes on the spot.
    __emit_cpp__("#if !defined(NATPY_RT_NO_GC)\n    sgcl::collector::force_collect(true);\n#endif")


def _died_after(call: str, tag: str) -> bool:
    # The object `tag` is finalized (once) and only after `call` was logged: it outlived the call using it.
    _force_collect()
    dead = "del " + tag
    return _log.count(dead) == 1 and call in _log and _log.index(call) < _log.index(dead)


class Part:
    tag: str
    uses: int

    def __init__(self, tag: str) -> None:
        self.tag = tag
        self.uses = 0

    def __del__(self) -> None:
        _log.append("del " + self.tag)

    def merge(self, other: Part) -> str:
        _log.append("merge " + other.tag)
        self.uses += 1
        return self.tag + "<" + other.tag


@value_type
@dataclass
class Vec:
    n: int

    def pair(self, other: Vec) -> str:
        return str(self.n) + "/" + str(other.n)


class Holder:
    part: Part

    def __init__(self, tag: str) -> None:
        self.part = Part(tag)


_current: Part = Part("g0")


def same_len(a: Part, b: Part) -> int:   # only dereferences its parameters: they are borrowed `T*`
    _log.append("same_len")
    return len(a.tag) + len(b.tag)


def one(x: int) -> str:
    return "one" + str(x)


def two(x: int) -> str:
    return "two" + str(x)


# ---- the receiver of a method call ----

def local_value(b: Part) -> str:
    cur = Part("l1")
    r = cur.merge(cur := b)
    return r + "|" + cur.tag


def local_statement(b: Part) -> str:
    cur = Part("l2")
    cur.merge(cur := b)
    return cur.tag


def local_return(b: Part) -> str:
    cur = Part("l3")
    return cur.merge(cur := b)


def param_receiver(p: Part, b: Part) -> str:
    return p.merge(p := b)


def global_receiver(b: Part) -> str:
    global _current
    return _current.merge(_current := b)


def nullable_receiver(b: Part) -> str:
    cur: Part | None = Part("n1")
    if cur is not None:
        return cur.merge(cur := b)
    return ""


def nullable_walrus_value(b: Part) -> str:
    cur: Part | None = None
    got = (cur := b)                       # the walrus has the value's type, `Part`
    return got.tag + ("" if cur is None else cur.tag)


def attribute_base(g: Holder) -> str:
    h = Holder("a1")
    return h.part.merge((h := g).part)


def subscript_base(b: Part) -> str:
    parts = [Part("s1")]
    return parts[0].merge((parts := [b])[0])


def comprehension_rebinds(bs: list[Part]) -> str:
    cur = Part("c1")
    return cur.merge([cur := b for b in bs][-1])   # the walrus binds this function's `cur` (PEP 572)


def value_type_receiver() -> str:
    v = Vec(1)
    return v.pair(v := Vec(2))                       # runs on the `Vec(1)` that `v` held


# ---- arguments, callees, augmented assignment ----

def borrowed_argument(b: Part) -> int:
    x = Part("x1")
    return same_len(x, x := b)            # x1 and the new part have equal-length tags: order-independent result


def callable_rebound() -> str:
    f: Callable[[int], str] = one
    return f(len((f := two)(1)))          # calls `one`, the function `f` held when the call started


def aug_name() -> int:
    n = 3
    n += (n := 5)                         # 3 + 5
    return n


def aug_receiver(b: Part) -> str:
    x = Part("u1")
    first = x
    x.uses += (x := b).uses + 7           # stores into the object `x` named before the walrus ran
    return str(first.uses) + "," + str(x.uses)


def attribute_store_target(b: Part) -> str:
    x = Part("t1")
    x.tag = (x := b).tag + "!"            # the value first, then the target: the store goes to the new `x`
    return x.tag


# ---- tests ----

def test_receiver_lives_through_the_call() -> None:
    _log.clear()
    assert local_value(Part("b1")) == "l1<b1|b1"
    assert _died_after("merge b1", "l1")
    assert local_statement(Part("b2")) == "b2"
    assert _died_after("merge b2", "l2")
    assert local_return(Part("b3")) == "l3<b3"
    assert _died_after("merge b3", "l3")
    assert param_receiver(Part("p1"), Part("b4")) == "p1<b4"
    assert _died_after("merge b4", "p1")
    assert global_receiver(Part("b5")) == "g0<b5"
    assert _died_after("merge b5", "g0")
    assert _current.tag == "b5"


def test_nullable_and_composite_receivers() -> None:
    _log.clear()
    assert nullable_receiver(Part("b6")) == "n1<b6"
    assert _died_after("merge b6", "n1")
    assert nullable_walrus_value(Part("b7")) == "b7b7"
    assert attribute_base(Holder("g1")) == "a1<g1"
    assert _died_after("merge g1", "a1")
    assert subscript_base(Part("b8")) == "s1<b8"
    assert _died_after("merge b8", "s1")
    assert comprehension_rebinds([Part("k1"), Part("k2")]) == "c1<k2"
    assert _died_after("merge k2", "c1")
    assert value_type_receiver() == "1/2"


def test_arguments_callees_and_augmented_assignment() -> None:
    _log.clear()
    assert borrowed_argument(Part("y1")) == 4
    assert _died_after("same_len", "x1")
    assert callable_rebound() == "one4"
    assert aug_name() == 8
    assert aug_receiver(Part("v1")) == "7,0"
    assert attribute_store_target(Part("w1")) == "w1!"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_receiver_lives_through_the_call, test_receiver_lives_through_the_call.__name__)
    registry.add_test_method(test_nullable_and_composite_receivers, test_nullable_and_composite_receivers.__name__)
    registry.add_test_method(test_arguments_callees_and_augmented_assignment,
                             test_arguments_callees_and_augmented_assignment.__name__)

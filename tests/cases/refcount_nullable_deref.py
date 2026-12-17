# natpy-test: kind=case expect=run
# summary: refcount-elision Phase 5 -- a frame-bound local held as a NullableRef (a local declared ahead of
#   its `for` loop, a narrowed `X | None` local or parameter) is dereferenced in place (`x.natpy_deref()->m()`)
#   instead of through a retaining `unwrap()` temporary. Observationally transparent: values, exceptions,
#   `__del__` counts, a method that drops its owner's only handle while it runs through a local alias, a module
#   global the callee rebinds (still retained), nested calls on one local, loops that rebind the local, and an
#   early return / exception while the local is borrowed.
# exercises: refcount-elision.md, memory-model.md, nullability.md §4

from __future__ import annotations
from test_registry import ITestRegistry
from natpy import __emit_cpp__

_log: list[str] = []


def _force_collect() -> None:
    # Default (SGCL) backend runs destructors later, off-thread; a blocking collection makes `__del__` observable
    # right after. No-op under --no-gc (already synchronous). Same macro natpy_rt/object.h branches on.
    __emit_cpp__("#if !defined(NATPY_RT_NO_GC)\n    sgcl::collector::force_collect(true);\n#endif")


class Owner:
    part: Part | None

    def __init__(self, tag: str) -> None:
        self.part = Part(tag, self)

    def detach_via_field(self) -> str:
        # Field-sourced receiver: `part` is narrowed, then the call clears the very field it was read from. The
        # read keeps its retain (a callee may drop the field's handle), so this must stay safe.
        if self.part is not None:
            return self.part.detach()
        return "none"


class Part:
    tag: str
    uses: int
    owner: Owner | None

    def __init__(self, tag: str, owner: Owner | None = None) -> None:
        self.tag = tag
        self.uses = 0
        self.owner = owner

    def __del__(self) -> None:
        _log.append("del " + self.tag)

    def touch(self) -> int:
        self.uses += 1
        return self.uses

    def label(self) -> str:
        return self.tag

    @property
    def weight(self) -> int:
        return len(self.tag)

    def fail(self) -> int:
        raise ValueError("boom " + self.tag)

    def detach(self) -> str:
        # The owner's handle to this part goes away while this method is still running; only the caller's own
        # handle (a local alias) keeps `self` alive from here on.
        if self.owner is not None:
            owner = self.owner
            self.owner = None
            owner.part = None
        self.uses += 1
        return self.tag + ":" + str(self.uses)

    def merge(self, other: Part) -> int:
        self.uses += 1
        return self.uses * 100 + other.uses * 10 + len(self.tag)

    def swap_global(self) -> int:
        global _current
        _current = None          # drops the module variable's handle to this very part
        self.uses += 1
        return self.uses + self.weight


_current: Part | None = None


class Calc:
    def add(self, x: int, y: int) -> int:
        return x + y

    def twice(self, x: int) -> int:
        return x * 2


# ---- deferred loop-target locals ----

def deferred_loop(parts: list[Part]) -> int:
    p: Part
    total = 0
    for p in parts:
        if p.label() != "skip" and p.weight > 0:
            total += p.touch() + p.weight
    return total


def loop_rebinds_local(parts: list[Part]) -> int:
    p: Part
    total = 0
    for p in parts:
        total += p.touch()
        p = Part("r" + p.label())        # rebinds the loop local; the old handle drops here
        total += p.weight + p.touch()
    return total


def early_return(parts: list[Part], stop: str) -> str:
    p: Part
    for p in parts:
        if p.label() == stop:
            return p.label() + "!"
        if p.label() == "bad":
            p.fail()
    return "end"


# ---- narrowed locals and parameters ----

def maybe(parts: list[Part], i: int) -> Part | None:
    if i < len(parts):
        return parts[i]
    return None


def narrowed_local(parts: list[Part], i: int) -> int:
    p = maybe(parts, i)
    if p is None:
        return -1
    return p.touch() + p.weight


def narrowed_param(c: Calc | None) -> int:
    if c is not None:
        return c.add(c.twice(3), c.twice(c.add(1, 2)))      # nested calls through one local
    return -1


def narrowed_store(p: Part | None) -> int:
    if p is not None:
        p.uses = 40
        t = p.touch()
        return p.uses + t
    return -1


def narrowed_arg(p: Part | None) -> int:
    if p is not None:
        return weigh(p)
    return -1


def weigh(p: Part) -> int:
    return p.weight + p.touch()


# ---- a method that clears its owner's field while called through a local alias (self-release) ----

def self_release_through_local() -> str:
    owner = Owner("alias")
    alias = owner.part
    if alias is not None:
        first = alias.detach()                   # owner.part is None now; `alias` is the only handle
        second = alias.touch()
        return first + "/" + alias.label() + "/" + str(second) + "/" + str(owner.part is None)
    return "none"


def self_release_through_field() -> str:
    owner = Owner("field")
    return owner.detach_via_field()


# ---- a module global the callee rebinds keeps its retaining read ----

def global_rebound_by_callee() -> int:
    global _current
    _current = Part("global")
    if _current is not None:
        return _current.swap_global()
    return -1


# ---- a walrus rebinding the local in the same expression ----

def walrus_rebinding(b: Part, flag: bool) -> int:
    cur: Part                            # bound on two branches: deferred NullableRef storage
    if flag:
        cur = Part("aa")
    else:
        cur = Part("ab")
    # The receiver is read first, then the walrus drops `cur`'s only handle to it while merge() runs: this read
    # must keep its retaining form.
    total = cur.merge(cur := b)
    return total + cur.weight


def closure_capture(flag: bool) -> int:
    cap: Part
    if flag:
        cap = Part("cap")
    else:
        cap = Part("cap2")
    f = lambda: cap.weight + cap.touch()     # reads the closure's own copy of the handle
    return f() + cap.weight


def raises_through_local(parts: list[Part]) -> str:
    try:
        return early_return(parts, "never")
    except ValueError as e:
        return "caught " + str(e)


# ---- tests ----

def test_deferred_loop_values() -> None:
    parts = [Part("ab"), Part("skip"), Part("cde")]
    assert deferred_loop(parts) == (1 + 2) + (1 + 3)
    assert deferred_loop(parts) == (2 + 2) + (2 + 3)
    assert loop_rebinds_local([Part("x"), Part("yz")]) == (1 + 2 + 1) + (1 + 3 + 1)


def test_early_exit_and_exception_while_borrowed() -> None:
    parts = [Part("a"), Part("b"), Part("c")]
    assert early_return(parts, "b") == "b!"
    assert early_return(parts, "zzz") == "end"
    assert early_return([Part("a"), Part("c")], "c") == "c!"
    assert raises_through_local([Part("a"), Part("bad")]) == "caught boom bad"
    assert raises_through_local([Part("a")]) == "end"


def test_narrowed_locals_and_params() -> None:
    parts = [Part("one"), Part("three")]
    assert narrowed_local(parts, 1) == 1 + 5
    assert narrowed_local(parts, 1) == 2 + 5
    assert narrowed_local(parts, 7) == -1
    assert narrowed_param(Calc()) == 6 + 6
    assert narrowed_param(None) == -1
    assert narrowed_store(Part("pq")) == 41 + 41
    assert narrowed_arg(Part("hello")) == 5 + 1
    assert narrowed_arg(None) == -1
    assert closure_capture(True) == 3 + 1 + 3
    assert closure_capture(False) == 4 + 1 + 4


def test_self_release_and_global_rebinding() -> None:
    assert self_release_through_local() == "alias:1/alias/2/True"
    assert self_release_through_field() == "field:1"
    assert global_rebound_by_callee() == 1 + 6
    assert _current is None
    assert walrus_rebinding(Part("bbb"), True) == 102 + 3 and walrus_rebinding(Part("bbb"), False) == 102 + 3


def test_destruction_counts() -> None:
    _log.clear()
    _force_collect()
    before = len(_log)
    self_release_through_local()
    _force_collect()
    assert len(_log) == before + 1           # the part dies once, when the alias's frame ends
    deferred_loop([Part("k1"), Part("k2")])
    _force_collect()
    assert len(_log) == before + 3           # both list elements die with the temporary list, once each
    loop_rebinds_local([Part("m1"), Part("m2")])
    _force_collect()
    assert len(_log) == before + 3 + 4       # two list elements and the two parts the loop created
    self_release_through_field()
    _force_collect()
    assert len(_log) == before + 8
    global_rebound_by_callee()
    _force_collect()
    assert len(_log) == before + 9


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_deferred_loop_values, test_deferred_loop_values.__name__)
    registry.add_test_method(test_early_exit_and_exception_while_borrowed, test_early_exit_and_exception_while_borrowed.__name__)
    registry.add_test_method(test_narrowed_locals_and_params, test_narrowed_locals_and_params.__name__)
    registry.add_test_method(test_self_release_and_global_rebinding, test_self_release_and_global_rebinding.__name__)
    registry.add_test_method(test_destruction_counts, test_destruction_counts.__name__)

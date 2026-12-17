# natpy-test: kind=case expect=run
# summary: refcount-elision -- a nested closure's by-value captures
#   (control-flow.md §2) are frame escapes only when the closure value itself
#   outlives the frame. An immediately-invoked lambda and a local closure
#   that is only ever called do NOT: their captures stay move/borrow
#   eligible, and behaviour is unchanged (values, and __del__ timing under
#   --no-gc). A returned or field-stored closure DOES outlive the frame: its
#   capture is kept owning and the captured object is still alive when the
#   closure runs after the creating function has returned.
# exercises: refcount-elision.md, control-flow.md §2

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable
from natpy import __emit_cpp__


class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def get(self) -> int:
        return self.v


# ---- 1. an immediately-invoked lambda is transparent ----

def iife_sum(a: Box, b: Box) -> int:
    # (lambda ...: ...)() -- never bound to a name, invoked on the spot; the
    # closure does not outlive this statement, so `a`/`b` are read in place.
    return (lambda: a.get() + b.get())()


def test_iife_transparent() -> None:
    assert iife_sum(Box(3), Box(4)) == 7
    x = Box(10)
    y = Box(20)
    assert iife_sum(x, y) == 30
    assert x.get() == 10 and y.get() == 20      # operands untouched


# ---- 2. a local closure that is only ever called is transparent ----

def call_only(p: Box, q: Box) -> int:
    f = lambda: p.get() * 2         # bound to `f`, only ever called
    def g() -> int:                 # bound to `g`, only ever called
        return q.get() + 1
    return f() + g() + f()          # `f` invoked twice


def test_call_only_local_closure() -> None:
    assert call_only(Box(5), Box(8)) == 5 * 2 + (8 + 1) + 5 * 2   # 29
    assert call_only(Box(0), Box(0)) == 1                          # 0 + 1 + 0


# ---- 3. capture read precedes the captured var's own last direct use ----

_seen: list[int] = []


def _consume(n: Box) -> int:
    _seen.append(n.v)              # n.v stored -- caller's handle may be moved/borrowed
    return n.v


def order_case(x: Box) -> int:
    f = lambda: x.get()           # captures x here (its own +1 / borrowed pointer)
    _consume(x)                   # x's last *direct* use in this frame
    return f()                    # still reads the live object


def test_capture_before_last_use() -> None:
    before = len(_seen)
    assert order_case(Box(99)) == 99
    assert _seen[before] == 99


# ---- 4. a returned closure keeps its captured parameter alive ----

def make_reader(p: Box) -> Callable[[], int]:
    return lambda: p.get()        # escapes via `return` -> `p` stays owning


def make_reader_def(p: Box) -> Callable[[], int]:
    def read() -> int:            # nested def, same escape route
        return p.get()
    return read


def test_returned_closure_keeps_capture() -> None:
    fn = make_reader(Box(77))     # the Box(77) temp has no other owner
    assert fn() == 77            # would be a use-after-free if `p` were borrowed
    assert fn() == 77
    gn = make_reader_def(Box(64))
    assert gn() == 64


# ---- 5. a field-stored closure keeps its captured parameter alive ----

class Keeper:
    _read: Callable[[], int]

    def __init__(self, b: Box) -> None:
        self._read = lambda: b.get()   # escapes into a field -> `b` stays owning

    def value(self) -> int:
        return self._read()


def test_stored_closure_keeps_capture() -> None:
    k = Keeper(Box(88))          # only the stored closure owns Box(88)
    assert k.value() == 88
    assert k.value() == 88


# ---- 6. __del__ timing is unchanged by the IIFE / call-only downgrades ----

_del_count: list[int] = []


class Res:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        # A ref-typed field (self.tag) is not safe to read from __del__ (no
        # cross-object finalization-order guarantee) -- count only, like
        # refcount_elision_moves.py's own observable-dtor fixture.
        _del_count.append(1)


def _force_collect() -> None:
    # Default (SGCL) backend runs destructors off-thread; a blocking collect
    # makes Res.__del__ observable. No-op under --no-gc (already synchronous).
    __emit_cpp__("#if !defined(NATPY_RT_NO_GC)\n    sgcl::collector::force_collect(true);\n#endif")


def iife_and_local(tag: str) -> int:
    r = Res(tag)
    total = (lambda: len(r.tag))()   # IIFE capture of a local, walked in place
    h = lambda: len(r.tag)           # call-only local capture of the same local
    return total + h()


def test_dtor_timing_unchanged() -> None:
    before = len(_del_count)
    got = iife_and_local("rc-a")
    _force_collect()
    assert got >= 2
    assert len(_del_count) == before + 1   # destroyed exactly once, at frame exit
    _ = iife_and_local("rc-b")
    _force_collect()
    assert len(_del_count) == before + 2   # destroyed exactly once more, not resurrected


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_iife_transparent, test_iife_transparent.__name__)
    registry.add_test_method(test_call_only_local_closure, test_call_only_local_closure.__name__)
    registry.add_test_method(test_capture_before_last_use, test_capture_before_last_use.__name__)
    registry.add_test_method(test_returned_closure_keeps_capture, test_returned_closure_keeps_capture.__name__)
    registry.add_test_method(test_stored_closure_keeps_capture, test_stored_closure_keeps_capture.__name__)
    registry.add_test_method(test_dtor_timing_unchanged, test_dtor_timing_unchanged.__name__)

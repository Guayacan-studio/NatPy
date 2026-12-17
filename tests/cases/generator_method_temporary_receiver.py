# natpy-test: kind=case expect=run
# summary: a generator *method* on a class reached through virtual inheritance
#          of `object`, reading a field declared on a distant base class,
#          iterating an external generator and yielding a fresh instance of
#          its own class -- iterated directly off a temporary receiver
#          (`for x in Ctor(...).gen_method():`), never bound to a local first.
# exercises: 03-semantics/control-flow.md's C++20 coroutine lowering for
#          generator *methods* specifically (as opposed to free generator
#          functions, already covered by generators.py)

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Iterator


# `Pure`/`Mid`/`Leaf` mirror pathlib.py's real `PurePath`/`PurePosixPath`/
# `Path` shape (a field declared two virtual-inheritance-of-object levels
# up from the generator method that reads it, `docs/01-type-system/
# classes-inheritance.md` §1) -- the minimal shape that reproduced a real
# NatPy compiler bug: a lazy generator *method*'s coroutine frame only
# actually dereferences its captured `this` on its very first `.resume()`
# (a generator's `initial_suspend()` is `suspend_always`), which happens
# *after* the full-expression that called the method returns. Calling the
# method directly on a freshly-constructed temporary receiver (never bound
# to a local) used to leave that `this` dangling the moment the temporary
# was destroyed at the end of that full expression -- masked under the GC
# backend (nothing frees the object promptly) but a real SIGSEGV/use-after-
# free under --no-gc (dropping the refcount to zero frees it immediately).
class Pure:
    _text: str

    def __init__(self, s: str) -> None:
        self._text = s


class Mid(Pure):
    pass


class Leaf(Mid):
    def gen(self) -> Iterator[Leaf]:
        for i in range(3):
            yield Leaf(self._text + str(i))


def test_generator_method_on_temporary_receiver() -> None:
    collected: list[str] = []
    # The crash-triggering shape: `.gen()` called directly on a temporary
    # `Leaf(...)`, iterated with no local ever binding the receiver.
    for item in Leaf("a").gen():
        collected.append(item._text)
    assert collected == ["a0", "a1", "a2"]


def test_generator_method_on_named_receiver_still_works() -> None:
    # Same generator method, but the receiver is bound to a local first --
    # this shape never crashed (the fix must not regress it).
    collected: list[str] = []
    named: Leaf = Leaf("b")
    for item in named.gen():
        collected.append(item._text)
    assert collected == ["b0", "b1", "b2"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_generator_method_on_temporary_receiver, test_generator_method_on_temporary_receiver.__name__
    )
    registry.add_test_method(
        test_generator_method_on_named_receiver_still_works, test_generator_method_on_named_receiver_still_works.__name__
    )

# natpy-test: kind=case expect=run
# summary: a `self.`-bound call to a `@staticmethod` generator method, both
#          from the SAME class that declares it and from a SUBCLASS that
#          inherits it unmodified (never redeclares/overrides it).
# exercises: 03-semantics/functions-and-calls.md's self/@staticmethod
#          dispatch combined with 03-semantics/control-flow.md's generator
#          lowering -- checker.cpp's generator_adapts_to_interface used to
#          evaluate the "does this method hide/adapt a base's Iterator[T]
#          declaration?" question against the CALL RECEIVER's static type
#          instead of the class that actually declares the static generator,
#          so any subclass with a base at all spuriously typed an inherited
#          (non-overriding) `self.<static generator>(...)` call as already
#          returning a real `Iterator[T]` object rather than the raw
#          `GeneratorImpl[T]` coroutine handle codegen actually emits --
#          producing a `->`-vs-`.` C++ compile error in the for-loop lowering
#          (`__it->__next__()` on a bare-value `GeneratorImpl<T>`).

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Iterator


class Base:
    @staticmethod
    def gen_values(n: int) -> Iterator[int]:
        i: int = 0
        while i < n:
            yield i
            i += 1

    def same_class_call(self, n: int) -> list[int]:
        # Same-class case: `self.` call to a @staticmethod generator declared
        # on this very class. Already fixed prior to this test; kept here as
        # a regression guard alongside the subclass case below.
        return list(self.gen_values(n))


class Sub(Base):
    def subclass_call(self, n: int) -> list[int]:
        # Subclass case: `Sub` never redeclares `gen_values` -- this is a
        # plain inherited call, not an override -- so it must compile and
        # behave identically to `same_class_call` above.
        return list(self.gen_values(n))


class Grandchild(Sub):
    def grandchild_call(self, n: int) -> list[int]:
        # Two inheritance hops from the declaring class: the fix must not be
        # a one-hop special case.
        return list(self.gen_values(n))


def test_same_class_static_generator_self_call() -> None:
    b: Base = Base()
    assert b.same_class_call(3) == [0, 1, 2]


def test_subclass_inherited_static_generator_self_call() -> None:
    s: Sub = Sub()
    assert s.subclass_call(4) == [0, 1, 2, 3]


def test_grandchild_inherited_static_generator_self_call() -> None:
    g: Grandchild = Grandchild()
    assert g.grandchild_call(2) == [0, 1]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_same_class_static_generator_self_call, test_same_class_static_generator_self_call.__name__
    )
    registry.add_test_method(
        test_subclass_inherited_static_generator_self_call, test_subclass_inherited_static_generator_self_call.__name__
    )
    registry.add_test_method(
        test_grandchild_inherited_static_generator_self_call, test_grandchild_inherited_static_generator_self_call.__name__
    )

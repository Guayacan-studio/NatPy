# natpy-test: kind=case expect=run
# summary: an override narrowing its return type at a covariant slot (Iterable[Node] overriding
#   Iterable[Base], ordinary mypy-clean Python) used to emit two incompatible C++ virtual
#   signatures ("virtual function has a different return type than the function it overrides") --
#   the checker accepted it (maybe_mark_covariant_view only fires on an expression flowing into a
#   typed slot, never on a method declaration's own signature) but codegen couldn't emit valid
#   C++. interface.cpp's resolve_override_covariant_returns now widens such an override's own
#   declared return type to the base's (licensed by the same generic-variance.md variance table),
#   so the single virtual method keeps one C++ signature at every level and the return statement's
#   real value flows through the pre-existing covariant-view machinery automatically.
# exercises: 03-semantics/generic-variance.md, 01-type-system/classes-inheritance.md
from __future__ import annotations

from abc import abstractmethod
from typing import Iterable
from test_registry import ITestRegistry


class ocr__Base:
    pass


class ocr__Node(ocr__Base):
    pass


class ocr__Fruit:
    pass


class ocr__Apple(ocr__Fruit):
    pass


class ocr__Parent:
    def items(self) -> Iterable[ocr__Base]:
        return [ocr__Base()]


# Valid covariant override: Iterable[Node] is a subtype of Iterable[Base] (Iterable infers
# covariant, generic-variance.md) -- real mypy accepts this unchanged.
class ocr__Child(ocr__Parent):
    def items(self) -> Iterable[ocr__Node]:
        return self.__items()

    def __items(self) -> Iterable[ocr__Node]:
        return [ocr__Node(), ocr__Node()]


# A second, independent override family sharing the same base method name, to make sure the
# widening is per-(class, method) and doesn't cross-contaminate unrelated hierarchies.
class ocr__OtherChild(ocr__Parent):
    def items(self) -> Iterable[ocr__Base]:
        return [ocr__Base(), ocr__Node()]


# A two-type-param covariant class (both K and V are output-only, so both infer covariant) --
# an override widening BOTH slots at once, not just one, exercises interface.cpp's
# resolve_override_covariant_returns checking every differing slot independently rather than
# capping at one (generic-variance.md §4).
class ocr__Pair[K, V]:
    @abstractmethod
    def key(self) -> K: ...

    @abstractmethod
    def val(self) -> V: ...


class ocr__PairParent:
    def pair(self) -> ocr__Pair[ocr__Base, ocr__Fruit]:
        raise NotImplementedError()


class ocr__NodeApplePair(ocr__Pair[ocr__Node, ocr__Apple]):
    def key(self) -> ocr__Node:
        return ocr__Node()

    def val(self) -> ocr__Apple:
        return ocr__Apple()


class ocr__PairChild(ocr__PairParent):
    def pair(self) -> ocr__Pair[ocr__Node, ocr__Apple]:
        return ocr__NodeApplePair()


def test_two_slot_covariant_override_return() -> None:
    p: ocr__PairParent = ocr__PairChild()
    pair = p.pair()
    assert isinstance(pair.key(), ocr__Base)
    assert isinstance(pair.val(), ocr__Fruit)


def test_covariant_override_return_via_base_typed_reference() -> None:
    p: ocr__Parent = ocr__Child()
    result = list(p.items())
    assert len(result) == 2


def test_covariant_override_return_via_concrete_reference() -> None:
    c = ocr__Child()
    assert len(list(c.items())) == 2


def test_unrelated_override_family_unaffected() -> None:
    p: ocr__Parent = ocr__OtherChild()
    assert len(list(p.items())) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_two_slot_covariant_override_return, test_two_slot_covariant_override_return.__name__
    )
    registry.add_test_method(
        test_covariant_override_return_via_base_typed_reference,
        test_covariant_override_return_via_base_typed_reference.__name__,
    )
    registry.add_test_method(
        test_covariant_override_return_via_concrete_reference,
        test_covariant_override_return_via_concrete_reference.__name__,
    )
    registry.add_test_method(
        test_unrelated_override_family_unaffected, test_unrelated_override_family_unaffected.__name__
    )

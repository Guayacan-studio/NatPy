# natpy-test: kind=case expect=run
# summary: a `[Concrete(), Other()]` literal passed where `Iterable[Base]`/`Sequence[Base]` is expected retargets its element type to `Base`, same as the existing `list[Base]` case
# exercises: 01-type-system/generics.md, 01-type-system/classes-inheritance.md, 02-runtime-library/collections.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Iterable, Sequence


class itertgt__Base:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag

    def label(self) -> str:
        return self.tag


class itertgt__Left(itertgt__Base):
    def __init__(self) -> None:
        super().__init__("L")


class itertgt__Right(itertgt__Base):
    def __init__(self) -> None:
        super().__init__("R")


class itertgt__Deep(itertgt__Left):
    def __init__(self) -> None:
        super().__init__()


def _joined_iterable(xs: Iterable[itertgt__Base]) -> str:
    out: str = ""
    for x in xs:
        out = out + x.label()

    return out


def _joined_sequence(xs: Sequence[itertgt__Base]) -> str:
    out: str = ""
    i: int = 0
    while i < len(xs):
        out = out + xs[i].label()
        i = i + 1

    return out


def test_mixed_literal_argument_upcasts_iterable() -> None:
    a: itertgt__Left = itertgt__Left()
    b: itertgt__Right = itertgt__Right()
    assert _joined_iterable([a, b]) == "LR"
    assert _joined_iterable([b, a]) == "RL"


def test_homogeneous_concrete_literal_argument_upcasts_iterable() -> None:
    # Every element is the SAME concrete subtype: first-element inference
    # would have produced `_Iterable[Left]`, which does not derive from the
    # declared `_Iterable[Base]` parameter without this retargeting.
    assert _joined_iterable([itertgt__Left(), itertgt__Left()]) == "LL"


def test_grandchild_literal_argument_upcasts_iterable() -> None:
    # Two hops up the chain (Deep -> Left -> Base).
    assert _joined_iterable([itertgt__Deep(), itertgt__Right()]) == "LR"


def test_mixed_literal_argument_upcasts_sequence() -> None:
    assert _joined_sequence([itertgt__Left(), itertgt__Right()]) == "LR"


def test_homogeneous_concrete_literal_argument_upcasts_sequence() -> None:
    assert _joined_sequence([itertgt__Left(), itertgt__Left()]) == "LL"


def test_grandchild_literal_argument_upcasts_sequence() -> None:
    assert _joined_sequence([itertgt__Deep(), itertgt__Right()]) == "LR"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_mixed_literal_argument_upcasts_iterable, test_mixed_literal_argument_upcasts_iterable.__name__
    )
    registry.add_test_method(
        test_homogeneous_concrete_literal_argument_upcasts_iterable,
        test_homogeneous_concrete_literal_argument_upcasts_iterable.__name__,
    )
    registry.add_test_method(
        test_grandchild_literal_argument_upcasts_iterable, test_grandchild_literal_argument_upcasts_iterable.__name__
    )
    registry.add_test_method(
        test_mixed_literal_argument_upcasts_sequence, test_mixed_literal_argument_upcasts_sequence.__name__
    )
    registry.add_test_method(
        test_homogeneous_concrete_literal_argument_upcasts_sequence,
        test_homogeneous_concrete_literal_argument_upcasts_sequence.__name__,
    )
    registry.add_test_method(
        test_grandchild_literal_argument_upcasts_sequence, test_grandchild_literal_argument_upcasts_sequence.__name__
    )

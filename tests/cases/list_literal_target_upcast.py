# natpy-test: kind=case expect=run
# summary: a `[Concrete(), Other()]` literal passed where a `list[Base]` is expected builds itself as `list[Base]` -- no per-element `cast(Base, x)` needed despite invariant generics
# exercises: 01-type-system/generics.md, 01-type-system/classes-inheritance.md, 02-runtime-library/collections.md

from __future__ import annotations
from test_registry import ITestRegistry


class upcast__Base:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag

    def label(self) -> str:
        return self.tag


class upcast__Left(upcast__Base):
    def __init__(self) -> None:
        super().__init__("L")


class upcast__Right(upcast__Base):
    def __init__(self) -> None:
        super().__init__("R")


class upcast__Deep(upcast__Left):
    def __init__(self) -> None:
        super().__init__()


def _joined(xs: list[upcast__Base]) -> str:
    out: str = ""
    i: int = 0
    while i < len(xs):
        out = out + xs[i].label()
        i = i + 1

    return out


def test_mixed_literal_argument_upcasts() -> None:
    a: upcast__Left = upcast__Left()
    b: upcast__Right = upcast__Right()
    assert _joined([a, b]) == "LR"
    assert _joined([b, a]) == "RL"


def test_homogeneous_concrete_literal_argument_upcasts() -> None:
    # Every element is the SAME concrete subtype: first-element inference
    # would have produced `list[Left]`, which invariance still refuses to
    # convert to `list[Base]`.
    assert _joined([upcast__Left(), upcast__Left()]) == "LL"


def test_grandchild_literal_argument_upcasts() -> None:
    # Two hops up the chain (Deep -> Left -> Base).
    assert _joined([upcast__Deep(), upcast__Right()]) == "LR"


def test_annotated_assignment_literal_upcasts() -> None:
    xs: list[upcast__Base] = [upcast__Left(), upcast__Right()]
    assert _joined(xs) == "LR"
    assert len(xs) == 2
    xs.append(upcast__Right())
    assert _joined(xs) == "LRR"


class upcast__Holder:
    items: list[upcast__Base]
    name: str

    def __init__(self, items: list[upcast__Base], name: str) -> None:
        self.items = items
        self.name = name


def test_constructor_argument_literal_upcasts() -> None:
    h: upcast__Holder = upcast__Holder([upcast__Left(), upcast__Right()], "h")
    assert _joined(h.items) == "LR"
    assert h.name == "h"


def test_keyword_constructor_argument_literal_upcasts() -> None:
    h: upcast__Holder = upcast__Holder(name="k", items=[upcast__Right(), upcast__Deep()])
    assert _joined(h.items) == "RL"
    assert h.name == "k"


def _count(xs: list[upcast__Base]) -> int:
    return len(xs)


def test_single_element_literal_upcasts() -> None:
    assert _count([upcast__Left()]) == 1
    assert _joined([upcast__Deep()]) == "L"


def test_exact_base_literal_is_unchanged() -> None:
    # Already exactly `list[Base]` by first-element inference -- the
    # retargeting must be a no-op here, not a second, conflicting rule.
    assert _joined([upcast__Base("x"), upcast__Base("y")]) == "xy"


def _joined_objects(xs: list[object]) -> int:
    return len(xs)


def test_object_target_still_boxes() -> None:
    # A `list[object]` target: every element widens to `object`, the same
    # universal-supertype case, just through boxing instead of an upcast.
    assert _joined_objects([upcast__Left(), upcast__Right()]) == 2


class upcast__Panel(upcast__Base):
    children: list[upcast__Base]

    def __init__(self, children: list[upcast__Base]) -> None:
        super().__init__("P")
        self.children = children


class upcast__KeywordSubPanel(upcast__Panel):
    def __init__(self) -> None:
        super().__init__(children=[upcast__Left(), upcast__Right()])


class upcast__PositionalSubPanel(upcast__Panel):
    def __init__(self) -> None:
        super().__init__([upcast__Right(), upcast__Deep()])


def test_super_init_literal_argument_upcasts() -> None:
    # `super().__init__(children=[...])` is the UI-tree shape this fix
    # exists for: the literal has to be built inline (a `super().__init__`
    # must be the first statement), so it cannot be pre-bound to a
    # `list[Base]`-annotated local first.
    kw: upcast__KeywordSubPanel = upcast__KeywordSubPanel()
    assert _joined(kw.children) == "LR"
    pos: upcast__PositionalSubPanel = upcast__PositionalSubPanel()
    assert _joined(pos.children) == "RL"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_mixed_literal_argument_upcasts, test_mixed_literal_argument_upcasts.__name__)
    registry.add_test_method(
        test_homogeneous_concrete_literal_argument_upcasts,
        test_homogeneous_concrete_literal_argument_upcasts.__name__,
    )
    registry.add_test_method(test_grandchild_literal_argument_upcasts, test_grandchild_literal_argument_upcasts.__name__)
    registry.add_test_method(test_annotated_assignment_literal_upcasts, test_annotated_assignment_literal_upcasts.__name__)
    registry.add_test_method(test_constructor_argument_literal_upcasts, test_constructor_argument_literal_upcasts.__name__)
    registry.add_test_method(
        test_keyword_constructor_argument_literal_upcasts,
        test_keyword_constructor_argument_literal_upcasts.__name__,
    )
    registry.add_test_method(test_single_element_literal_upcasts, test_single_element_literal_upcasts.__name__)
    registry.add_test_method(test_exact_base_literal_is_unchanged, test_exact_base_literal_is_unchanged.__name__)
    registry.add_test_method(test_object_target_still_boxes, test_object_target_still_boxes.__name__)
    registry.add_test_method(test_super_init_literal_argument_upcasts, test_super_init_literal_argument_upcasts.__name__)

# natpy-test: kind=case expect=run
# summary: a generic *generator* (`yield`-based) called with non-primitive arguments must substitute its
#   own type params into its element type at the call site, so a tuple-unpacking `for c, d in ...` target
#   gets real, member-bearing types -- the shape `zip`/`enumerate`/`map`/`filter` (generic generators in
#   natpy_stdlib/builtins.py) all have. Before `infer_generator_element_type` (commit 3f9c8ba) the
#   destructured targets came out fully unresolved, and any method call on them failed the C++ compile
#   with "no member named ..." -- which also made an `assert ... is not None` on a local derived from one
#   look like lost narrowing (known-gaps.md #6's original, mis-diagnosed report).
# exercises: 01-type-system/generics.md, 03-semantics/control-flow.md, 05-stdlib/builtins.md

from __future__ import annotations
from test_registry import ITestRegistry
from dataclasses import dataclass
from typing import Iterable, Iterator, Sequence


@dataclass
class Cell:
    size: int
    actual: int

    def get_size(self) -> int:
        return self.size

    def set_actual(self, value: int) -> None:
        self.actual = value

    def get_actual(self) -> int:
        return self.actual


@dataclass
class Child:
    weight: int

    def get_weight(self) -> int:
        return self.weight


def pairs[T, U](a: Iterable[T], b: Iterable[U]) -> Iterator[tuple[T, U]]:
    a_list: list[T] = []
    for x in a:
        a_list.append(x)

    b_list: list[U] = []
    for y in b:
        b_list.append(y)

    i = 0
    while i < len(a_list) and i < len(b_list):
        yield a_list[i], b_list[i]
        i += 1


def generic_generator_zip__main() -> None:
    children = [Child(2), Child(3), Child(5)]
    cells = [Cell(10, 0), Cell(20, 0), Cell(30, 0)]

    # a hand-written generic generator, tuple-unpacked in the for target
    total = 0
    for c, d in pairs(children, cells):
        d.set_actual(c.get_weight() * d.get_size())
        total += d.get_actual()

    assert total == 2 * 10 + 3 * 20 + 5 * 30

    # the same shape through the stdlib's own generic generator, zip()
    total2 = 0
    for c2, d2 in zip(children, cells):
        d2.set_actual(c2.get_weight() + d2.get_size())
        total2 += d2.get_actual()

    assert total2 == (2 + 10) + (3 + 20) + (5 + 30)

    # enumerate() over a non-primitive element type
    total3 = 0
    for i3, d3 in enumerate(cells):
        total3 += i3 * d3.get_size()

    assert total3 == 0 * 10 + 1 * 20 + 2 * 30

    # a generic generator bound to a local first, then driven -- element type must survive the binding
    stored = pairs(children, cells)
    total4 = 0
    for c4, d4 in stored:
        total4 += c4.get_weight() + d4.get_size()

    assert total4 == (2 + 10) + (3 + 20) + (5 + 30)


@dataclass
class IDefinitionBase:
    def get_desired(self) -> int:
        raise NotImplementedError()

    def set_actual(self, value: int) -> None:
        raise NotImplementedError()

    def get_actual(self) -> int:
        raise NotImplementedError()


@dataclass
class ColumnDefinition(IDefinitionBase):
    desired: int
    actual: int

    def get_desired(self) -> int:
        return self.desired

    def set_actual(self, value: int) -> None:
        self.actual = value

    def get_actual(self) -> int:
        return self.actual


# grid_panel.py's `_arrange_dimension` shape exactly: an interface-typed `Sequence` zipped
# against a list-of-lists, destructured, with methods called on the interface-typed target.
def arrange_dimension(children: list[list[Child]], definitions: Sequence[IDefinitionBase]) -> int:
    offset = 0
    for cs, d in zip(children, definitions):
        d.set_actual(d.get_desired() + len(cs))
        offset += d.get_actual()

    return offset


def generic_generator_interface_zip__main() -> None:
    cols: list[IDefinitionBase] = [ColumnDefinition(10, 0), ColumnDefinition(20, 0)]
    kids = [[Child(1), Child(2)], [Child(3)]]
    assert arrange_dimension(kids, cols) == (10 + 2) + (20 + 1)


@dataclass
class Item:
    stars: float | None


# known-gaps.md #6's own repro: a loop-reassigned local narrowed by `assert ... is not None`
# inside a zip()-destructuring for loop.
def sum_stars(items: list[Item], multipliers: list[float]) -> int:
    total: int = 0
    for it, m in zip(items, multipliers):
        stars = it.stars
        assert stars is not None
        total += int(stars * m)

    return total


def generic_generator_zip_narrowing__main() -> None:
    items = [Item(1.5), Item(2.0)]
    assert sum_stars(items, [2.0, 3.0]) == 3 + 6


def test_generic_generator_zip_unpack_element_type() -> None:
    generic_generator_zip__main()
    generic_generator_interface_zip__main()
    generic_generator_zip_narrowing__main()


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_generic_generator_zip_unpack_element_type,
                             test_generic_generator_zip_unpack_element_type.__name__)

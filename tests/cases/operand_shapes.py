# natpy-test: kind=case expect=run
# summary: operands of a shape of their own -- a Callable property compared with itself, a slice copied into a list of another
#   type, None passed to a lambda without annotations, and the bound method of a generator that overrides an ordinary one
# exercises: 03-semantics/operators-dunders.md §8; 03-semantics/control-flow.md §2a, §3; 02-runtime-library/collections.md §1
from __future__ import annotations

from collections.abc import Callable, Iterator

from test_registry import ITestRegistry

reads: list[int] = []


def double(n: int) -> int:
    return n * 2


class Holder:
    @property
    def f(self) -> Callable[[int], int]:
        reads.append(1)
        return double


class Numbers:
    def each(self) -> Iterator[int]:
        return iter([1, 2])


class Counted(Numbers):
    def each(self) -> Iterator[int]:
        yield 3
        yield 4


def test_operand_shapes() -> None:
    h = Holder()
    assert h.f == h.f and len(reads) == 2
    xs = [1, 2, 3]
    ys = list[object](xs[0:2])
    ys.append("s")
    assert ys == [1, 2, "s"] and xs == [1, 2, 3] and list(xs[1:]) == [2, 3]
    is_none = lambda x: x is None
    assert is_none(None)
    each: Callable[[], Iterator[int]] = Counted().each
    assert list(each()) == [3, 4]
    plain: Callable[[], Iterator[int]] = Numbers().each
    assert list(plain()) == [1, 2]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_operand_shapes, test_operand_shapes.__name__)

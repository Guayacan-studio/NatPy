# natpy-test: kind=case expect=run
# summary: a `*args`/`**kwargs` whose per-item type names a type parameter -- the callee's
#          own (bound from every argument, joined) or a generic receiver's -- collects with
#          this call site's concrete element type, coercing each item into it
# exercises: 03-semantics/functions-and-calls.md, 03-semantics/generic-variance.md

from __future__ import annotations
from itertools import chain
from typing import Iterable
from typing import Iterator
from typing import Sequence
from test_registry import ITestRegistry


class vge__Base:
    def name(self) -> str:
        return 'base'


class vge__Node(vge__Base):
    def name(self) -> str:
        return 'node'


class vge__Bag[T]:
    items: list[T]

    def __init__(self) -> None:
        self.items = []

    def update(self, *others: Iterable[T]) -> None:
        for other in others:
            for x in other:
                self.items.append(x)

    def put(self, *values: T) -> None:
        for v in values:
            self.items.append(v)

    def tag_all(self, **tags: T) -> int:
        count = 0
        for key in tags.keys():
            count += 1
            self.items.append(tags[key])
        return count


def vge__collect[T](*values: T) -> list[T]:
    out: list[T] = []
    for v in values:
        out.append(v)
    return out


def vge__chain_all[T](*iterables: Iterable[T]) -> Iterator[T]:
    for it in iterables:
        for x in it:
            yield x


def vge__tagged[T, U = str](item: T, *tags: U, **named: U) -> list[T]:
    return [item for _ in range(1 + len(tags) + len(named))]


def vge__kept[T: vge__Base](n: int, *more: T) -> int:
    return n + len(more)


def vge__empties[T, U = str](*items: T, **named: U) -> list[T]:
    return [item for item in items]


def vge__count(items: Iterable[vge__Base]) -> int:
    total = 0
    for _ in items:
        total += 1
    return total


def test_generic_receiver_vararg() -> None:
    ints = vge__Bag[int]()
    ints.update([1, 2], (x for x in [3, 4]))
    assert len(ints.items) == 4
    ints.put(5, 6)
    assert len(ints.items) == 6
    assert ints.tag_all(a=7, b=8) == 2
    assert len(ints.items) == 8


def test_generic_receiver_vararg_widens_elements() -> None:
    bag = vge__Bag[vge__Base]()
    nodes: list[vge__Node] = [vge__Node(), vge__Node()]
    bag.update(nodes)
    bag.update(x for x in nodes)
    extra: Sequence[vge__Node] = [vge__Node()]
    bag.update(extra)
    assert len(bag.items) == 5
    assert bag.items[0].name() == 'node'
    bag.put(vge__Node(), vge__Base())
    assert len(bag.items) == 7


def test_free_generic_vararg_joins_arguments() -> None:
    node = vge__Node()
    base = vge__Base()
    mixed: list[vge__Base] = vge__collect(node, base)
    assert len(mixed) == 2
    assert mixed[0].name() == 'node'
    assert mixed[1].name() == 'base'
    numbers: list[float] = vge__collect(1, 2.5)
    assert len(numbers) == 2
    assert numbers[0] == 1.0
    assert numbers[1] == 2.5


def test_empty_collections() -> None:
    """Nothing collected says `U`: its default does, its bound, or the slot of the result."""
    assert vge__tagged(1) == [1] and vge__tagged(1, 2, 3) == [1, 1, 1] and vge__tagged("a", k=2) == ["a", "a"]
    assert vge__kept(4) == 4 and vge__kept(4, vge__Node()) == 5
    a: list[int] = vge__empties()
    b: list[str] = vge__empties() if len(a) == 0 else vge__empties()
    a.append(1)
    b.append("b")
    assert a == [1] and b == ["b"]


def test_generic_vararg_generator() -> None:
    total = 0
    for v in vge__chain_all([1, 2], [3]):
        total += v
    assert total == 6
    values: list[int] = list(vge__chain_all([1, 2], [3]))
    assert values == [1, 2, 3]
    bases: list[vge__Base] = [vge__Base()]
    nodes: Sequence[vge__Node] = [vge__Node(), vge__Node()]
    assert vge__count(vge__chain_all(bases, nodes)) == 3


def test_itertools_chain_varargs() -> None:
    assert list(chain([1, 2], [3])) == [1, 2, 3]
    bases: list[vge__Base] = [vge__Base()]
    nodes: Sequence[vge__Node] = [vge__Node()]
    assert vge__count(chain(bases, nodes)) == 2
    names: list[str] = []
    for x in chain(['a'], ['b', 'c']):
        names.append(x)
    assert names == ['a', 'b', 'c']
    assert len(list(chain[int]())) == 0


def vge__first_name(items: Sequence[vge__Base]) -> str:
    return items[0].name()


def test_sequence_is_covariant() -> None:
    # `Sequence`'s own `index`/`count` take a method-level `value: U`, which shadows `T`
    # and keeps it output-only, so a `Sequence[Node]` is a `Sequence[Base]` (through an
    # automatically synthesized view).
    nodes: list[vge__Node] = [vge__Node(), vge__Node()]
    assert vge__first_name(nodes) == 'node'
    seq: Sequence[vge__Node] = nodes
    assert vge__first_name(seq) == 'node'
    assert vge__count(seq) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_sequence_is_covariant, test_sequence_is_covariant.__name__)
    registry.add_test_method(test_generic_receiver_vararg, test_generic_receiver_vararg.__name__)
    registry.add_test_method(test_generic_receiver_vararg_widens_elements,
                             test_generic_receiver_vararg_widens_elements.__name__)
    registry.add_test_method(test_free_generic_vararg_joins_arguments,
                             test_free_generic_vararg_joins_arguments.__name__)
    registry.add_test_method(test_empty_collections, test_empty_collections.__name__)
    registry.add_test_method(test_generic_vararg_generator, test_generic_vararg_generator.__name__)
    registry.add_test_method(test_itertools_chain_varargs, test_itertools_chain_varargs.__name__)

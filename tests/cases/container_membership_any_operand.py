# natpy-test: kind=case expect=run
# summary: `x in c` / index / count accept an operand of any static type (CPython's
#          `__contains__(self, key: object)`), matching by Python `==` -- a supertype or
#          `object` operand, a boxed value, and the int/float/bool numeric tower
# exercises: 02-runtime-library/collections.md, 03-semantics/operators-dunders.md

from __future__ import annotations
from collections import OrderedDict
from test_registry import ITestRegistry


class membership__Base:
    pass


class membership__Node(membership__Base):
    pass


class membership__Tagged:
    tag: int

    def __init__(self, tag: int) -> None:
        self.tag = tag

    def __eq__(self, other: membership__Tagged) -> bool:
        return self.tag == other.tag

    def __hash__(self) -> int:
        return self.tag


class membership__TaggedNode(membership__Tagged):
    pass


class membership__Group:
    __items: dict[membership__Node, int]

    def __init__(self) -> None:
        self.__items = {}

    def add(self, node: membership__Node) -> None:
        self.__items[node] = 1

    def __contains__(self, item: object) -> bool:
        return item in self.__items


def membership__in_list(child: membership__Base, nodes: list[membership__Node]) -> bool:
    return child in nodes


def membership__in_set(child: membership__Base, nodes: set[membership__Node]) -> bool:
    return child in nodes


def membership__in_dict(child: membership__Base, nodes: dict[membership__Node, int]) -> bool:
    return child in nodes


def test_supertype_operand_in_containers() -> None:
    a = membership__Node()
    b = membership__Node()
    other = membership__Base()
    assert membership__in_list(a, [a, b])
    assert not membership__in_list(other, [a, b])
    nodes: set[membership__Node] = {a, b}
    assert membership__in_set(a, nodes)
    assert not membership__in_set(other, nodes)
    by_node: dict[membership__Node, int] = {a: 1}
    assert membership__in_dict(a, by_node)
    assert not membership__in_dict(other, by_node)


def test_object_operand_in_typed_containers() -> None:
    a = membership__Node()
    group = membership__Group()
    group.add(a)
    assert a in group
    assert membership__Node() not in group
    assert 'text' not in group
    assert 7 not in group


def test_cross_type_eq_is_honored() -> None:
    # A base class's own `__eq__`/`__hash__` makes a plain base instance equal to a
    # subclass element, exactly as in CPython -- being a different type is not enough
    # to answer "not a member".
    node = membership__TaggedNode(4)
    holder: set[membership__TaggedNode] = {node}
    probe = membership__Tagged(4)
    assert probe in holder
    assert membership__Tagged(5) not in holder
    seq: list[membership__TaggedNode] = [node]
    assert probe in seq
    assert seq.index(probe) == 0
    assert seq.count(probe) == 1


def test_numeric_operands_never_narrow() -> None:
    ints: set[int] = {1, 2, 3}
    assert 1.0 in ints
    assert 1.5 not in ints
    assert True in ints
    floats: set[float] = {1.5, 2.5}
    assert 1.5 in floats
    assert 2 not in floats
    nums: list[int] = [1, 2, 3]
    assert 2.0 in nums
    assert 2.5 not in nums
    assert nums.index(3.0) == 2
    assert nums.count(1.0) == 1
    assert 1.5 not in range(3)
    assert 1.0 in range(3)
    assert 2 in range(3)


def test_boxed_operands() -> None:
    values: list[object] = [1, 'two', 3.5]
    assert 1 in values
    assert 'two' in values
    assert 3.5 in values
    assert 'three' not in values
    keys: dict[object, int] = {}
    keys.update([(5, 5)])
    assert 5 in keys
    assert 6 not in keys
    assert 'five' not in keys


def test_index_count_with_object_operand() -> None:
    a = membership__Node()
    b = membership__Node()
    nodes: list[membership__Node] = [a, b, a]
    probe: membership__Base = a
    assert nodes.index(probe) == 0
    assert nodes.count(probe) == 2
    assert nodes.index(probe, 1) == 2
    assert nodes.count(membership__Base()) == 0
    words: list[str] = ['a', 'b', 'a', 'c']
    assert words.index('a', 1) == 2
    assert words.index('a', -2) == 2
    assert words.index('b', 0, 2) == 1
    assert words.count('a') == 2
    pairs: tuple[int, ...] = (1, 2, 3, 2)
    assert pairs.index(2) == 1
    assert pairs.count(2) == 2
    assert 2.0 in pairs
    assert 9 not in pairs


def test_ordered_dict_and_tuple_membership() -> None:
    a = membership__Node()
    od = OrderedDict[membership__Node, int]()
    od[a] = 1
    probe: membership__Base = a
    assert probe in od
    assert membership__Base() not in od
    fixed: tuple[int, str] = (1, 'x')
    assert 1 in fixed
    assert 'x' in fixed
    assert 2 not in fixed


def test_str_membership() -> None:
    text = 'hello world'
    assert 'world' in text
    assert 'worlds' not in text
    letter = 'h'
    assert letter in text


def test_remove_and_discard_by_value() -> None:
    a = membership__Node()
    b = membership__Node()
    nodes: list[membership__Node] = [a, b]
    nodes.remove(a)
    assert len(nodes) == 1
    assert b in nodes
    tagged: list[membership__TaggedNode] = [membership__TaggedNode(1), membership__TaggedNode(2)]
    tagged.remove(membership__TaggedNode(1))
    assert len(tagged) == 1
    assert tagged[0].tag == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_supertype_operand_in_containers, test_supertype_operand_in_containers.__name__)
    registry.add_test_method(test_object_operand_in_typed_containers, test_object_operand_in_typed_containers.__name__)
    registry.add_test_method(test_cross_type_eq_is_honored, test_cross_type_eq_is_honored.__name__)
    registry.add_test_method(test_numeric_operands_never_narrow, test_numeric_operands_never_narrow.__name__)
    registry.add_test_method(test_boxed_operands, test_boxed_operands.__name__)
    registry.add_test_method(test_index_count_with_object_operand, test_index_count_with_object_operand.__name__)
    registry.add_test_method(test_ordered_dict_and_tuple_membership, test_ordered_dict_and_tuple_membership.__name__)
    registry.add_test_method(test_str_membership, test_str_membership.__name__)
    registry.add_test_method(test_remove_and_discard_by_value, test_remove_and_discard_by_value.__name__)

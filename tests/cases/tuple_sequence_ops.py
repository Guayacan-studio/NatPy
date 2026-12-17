# natpy-test: kind=case expect=run
# summary: fixed tuples as sequences -- iteration yields the slots' join (T for a homogeneous tuple), in/len/runtime and negative indexing/slicing, truthiness, or/and with other shapes, and conversion wherever a Sequence/Collection/Iterable is expected, and count()/index() (with start/stop and the not-found ValueError)
# exercises: 02-runtime-library/tuple.md §4 §6, 03-semantics/control-flow.md §1

from __future__ import annotations
from typing import Collection
from typing import Iterable
from typing import Sequence
from test_registry import ITestRegistry


class Shape:
    def area(self) -> int:
        return 0


class Square(Shape):
    side: int

    def __init__(self, side: int) -> None:
        self.side = side

    def area(self) -> int:
        return self.side * self.side


class Rect(Shape):
    w: int
    h: int

    def __init__(self, w: int, h: int) -> None:
        self.w = w
        self.h = h

    def area(self) -> int:
        return self.w * self.h


class Node:
    size: int

    def __init__(self, size: int) -> None:
        self.size = size


def total(xs: Iterable[int]) -> int:
    t = 0
    for x in xs:
        t += x
    return t


def seq_len(xs: Sequence[Node]) -> int:
    return len(xs)


def first_over(t: tuple[int, int, int], limit: int) -> int:
    for x in t:
        if x > limit:
            return x
    return -1


def test_homogeneous_iteration_yields_element_type() -> None:
    rows = [list[int](), list[int]()]
    for i in (0, 1):
        for j in (0, 1):
            rows[i].append(i * 10 + j)
    assert rows == [[0, 1], [10, 11]]
    pair: tuple[Node, Node] = (Node(1), Node(2))
    size = 0
    for n in pair:
        size += n.size
    assert size == 3
    nested: tuple[tuple[Node, Node], tuple[Node, Node]] = ((Node(1), Node(2)), (Node(3), Node(4)))
    assert sum(n.size for q in nested for n in q) == 10
    assert [n.size * 2 for q in nested for n in q] == [2, 4, 6, 8]
    assert {x % 2 for x in (1, 2, 3)} == {0, 1}
    assert {x: x * x for x in (2, 3)} == {2: 4, 3: 9}
    empty_seen = 0
    for e in ():
        empty_seen += 1
    assert empty_seen == 0


def test_heterogeneous_iteration_joins() -> None:
    shapes = (Square(2), Rect(2, 3))
    areas = 0
    for s in shapes:
        areas += s.area()
    assert areas == 10
    mixed = (1, "a", 2.5)
    printed = [str(m) for m in mixed]
    assert printed == ["1", "a", "2.5"]
    assert [str(x) for x in (1, 2.0)] == ["1", "2.0"]


def test_control_flow_inside_tuple_loops() -> None:
    t: tuple[int, int, int] = (1, 2, 3)
    before = 0
    for x in t:
        if x == 2:
            break
        before += 1
    assert before == 1
    odd = 0
    for x in t:
        if x % 2 == 0:
            continue
        odd += x
    assert odd == 4
    assert first_over(t, 1) == 2
    assert first_over(t, 5) == -1
    last = 0
    for last in t:
        pass
    assert last == 3


def test_membership_len_indexing() -> None:
    t: tuple[int, int, int] = (1, 2, 3)
    x = 2
    assert x in t
    assert 5 not in t
    assert x in (1, 2, 3)
    assert x not in (1, "a")
    assert "a" in (1, "a")
    assert len(t) == 3
    assert len(()) == 0
    assert t[-1] == 3
    assert t[-3] == 1
    i = 1
    assert t[i] == 2
    assert t[-i] == 3
    try:
        print(t[i + 5])
    except IndexError as err:
        assert str(err) == "tuple index out of range"
    assert t[1:] == (2, 3)
    assert t[::-1] == (3, 2, 1)
    assert t[5:] == ()
    assert t[:-1] == (1, 2)
    assert t[i:] == (2, 3)


def test_builtins_and_sequence_parameters() -> None:
    t: tuple[int, int, int] = (3, 1, 2)
    assert sum(t) == 6
    assert max(t) == 3
    assert min(t) == 1
    assert sorted(t) == [1, 2, 3]
    assert list(t) == [3, 1, 2]
    assert total(t) == 6
    assert total((4, 5)) == 9
    assert seq_len((Node(1), Node(2))) == 2
    nodes: list[int] = []
    nodes.extend((7, 8))
    assert nodes == [7, 8]


def member_of_collection(child: Node, has_nodes: bool, a: Node, b: Node) -> bool:
    nodes: Collection[Node]
    if has_nodes:
        nodes = (a, b)
    else:
        nodes = ()
    return child not in nodes


def test_tuple_into_abstract_locals() -> None:
    a = Node(1)
    b = Node(2)
    assert not member_of_collection(a, True, a, b)
    assert member_of_collection(a, False, a, b)
    seq: Sequence[int] = (1, 2, 3)
    assert seq[1] == 2 and len(seq) == 3
    it: Iterable[str] = ("x", "y")
    assert "".join(it) == "xy"


def quad_total(quad: tuple[tuple[Node, Node], tuple[Node, Node]] | None) -> int:
    if not quad:
        return -1
    return sum(node.size for q in quad or () for node in q)


def quad_total_list_fallback(quad: tuple[tuple[Node, Node], tuple[Node, Node]] | None) -> int:
    n = 0
    for q in quad or []:
        for node in q:
            n += node.size
    return n


def test_truthiness_and_boolops() -> None:
    t: tuple[int, int] = (1, 2)
    e = ()
    assert t
    assert not e
    assert bool(t) and not bool(e)
    opt: tuple[int, int] | None = None
    assert not opt
    opt = (3, 4)
    assert opt
    quad = ((Node(1), Node(2)), (Node(3), Node(4)))
    assert quad_total(None) == -1
    assert quad_total(quad) == 10
    assert quad_total_list_fallback(None) == 0
    assert quad_total_list_fallback(quad) == 10
    picked = e or (5, 6, 7)
    assert list(picked) == [5, 6, 7]
    assert len(t and ()) == 0


class Quad:
    quad: tuple[tuple[Node, Node], tuple[Node, Node]] | None

    def __init__(self) -> None:
        self.quad = None


def narrowed_total(q: tuple[int, int] | None, holder: Quad) -> int:
    n = 0
    if q is not None:
        for x in q:
            n += x
        n += sum(y for y in q) + len(q) + q[-1]
        first, second = q
        n += first * second
    if holder.quad is not None:
        for pair in holder.quad:
            for node in pair:
                n += node.size
        top, bottom = holder.quad
        n += top[0].size + bottom[1].size
    if holder.quad:
        queue: list[Node] = []
        queue.extend(holder.quad[0])
        queue.extend(holder.quad[1])
        n += len(queue)
    return n


def test_narrowed_nullable_tuples() -> None:
    holder = Quad()
    assert narrowed_total(None, holder) == 0
    assert narrowed_total((1, 2), holder) == 12
    holder.quad = ((Node(1), Node(2)), (Node(3), Node(4)))
    assert narrowed_total(None, holder) == 19


def test_none_and_nullable_slots() -> None:
    nones = 0
    total = 0
    for x in (1, None, 3):
        if x is None:
            nones += 1
        else:
            total += x
    assert nones == 1 and total == 4
    y = 2
    assert y not in (1, None)
    assert None in (1, None)
    assert None not in (1, 2)
    maybe: int | None = 4
    t: tuple[int, int] = (4, 5)
    assert maybe in t
    n = Node(1)
    m: Node | None = n
    nodes = (n, Node(2))
    assert m in nodes
    assert Node(3) not in nodes
    assert [str(v) for v in (None, "a")] == ["None", "a"]


def test_var_tuple_iteration() -> None:
    vt: tuple[int, ...] = (1, 2, 3)
    assert [y * 2 for y in vt] == [2, 4, 6]
    s = 0
    for y in vt:
        s += y
    assert s == 6
    i = 1
    assert vt[i] == 2 and 2 in vt and len(vt) == 3 and sum(vt) == 6


def test_count_index() -> None:
    t = (1, 2, 1, 3)
    assert t.count(1) == 2
    assert t.count(5) == 0
    assert t.index(2) == 1
    assert t.index(1, 1) == 2
    assert t.index(1, -2) == 2
    assert t.index(3, 0, 10) == 3
    mixed = ("a", 1, 2.0)
    assert mixed.count(2) == 1
    assert mixed.index("a") == 0
    try:
        t.index(9)
        assert False
    except ValueError as e:
        assert str(e) == "tuple.index(x): x not in tuple"
    try:
        t.index(1, 3)
        assert False
    except ValueError:
        pass


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_count_index, test_count_index.__name__)
    registry.add_test_method(test_homogeneous_iteration_yields_element_type, test_homogeneous_iteration_yields_element_type.__name__)
    registry.add_test_method(test_heterogeneous_iteration_joins, test_heterogeneous_iteration_joins.__name__)
    registry.add_test_method(test_control_flow_inside_tuple_loops, test_control_flow_inside_tuple_loops.__name__)
    registry.add_test_method(test_membership_len_indexing, test_membership_len_indexing.__name__)
    registry.add_test_method(test_builtins_and_sequence_parameters, test_builtins_and_sequence_parameters.__name__)
    registry.add_test_method(test_tuple_into_abstract_locals, test_tuple_into_abstract_locals.__name__)
    registry.add_test_method(test_truthiness_and_boolops, test_truthiness_and_boolops.__name__)
    registry.add_test_method(test_narrowed_nullable_tuples, test_narrowed_nullable_tuples.__name__)
    registry.add_test_method(test_none_and_nullable_slots, test_none_and_nullable_slots.__name__)
    registry.add_test_method(test_var_tuple_iteration, test_var_tuple_iteration.__name__)

# natpy-test: kind=case expect=run
# summary: tuple-target assignment (a, b = c, d), the subscript-swap idiom, mixed target kinds, and unpacking a tuple-typed call result
# exercises: 02-runtime-library/tuple.md, 03-semantics/control-flow.md

from __future__ import annotations
from test_registry import ITestRegistry


# ---- tuple_target_assign_plain ----

def test_tuple_target_assign_plain() -> None:
    a: int = 1
    b: int = 2
    a, b = 3, 4
    assert a == 3
    assert b == 4

    a, b = b, a
    assert a == 4
    assert b == 3


# ---- tuple_target_assign_subscript_swap ----

def test_tuple_target_assign_subscript_swap() -> None:
    arr: list[int] = [10, 20, 30, 40]
    i: int = 0
    j: int = 3
    arr[i], arr[j] = arr[j], arr[i]
    assert arr[0] == 40
    assert arr[1] == 20
    assert arr[2] == 30
    assert arr[3] == 10

    # Adjacent-index swap (aliasing edge case: i and j are literal neighbors).
    arr[1], arr[2] = arr[2], arr[1]
    assert arr[1] == 30
    assert arr[2] == 20


# ---- tuple_target_assign_mixed_kinds ----

class tuple_target_assign_mixed_kinds__Box:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

    def swap_with(self, y: int) -> int:
        self.x, y = y, self.x
        return y


def test_tuple_target_assign_mixed_kinds() -> None:
    box: tuple_target_assign_mixed_kinds__Box = tuple_target_assign_mixed_kinds__Box(5)
    old_x: int = box.swap_with(99)
    assert box.x == 99
    assert old_x == 5


# ---- tuple_target_assign_call_result ----

def tuple_target_assign_call_result__pair() -> tuple[int, str]:
    return 7, 'seven'


def test_tuple_target_assign_call_result() -> None:
    n, s = tuple_target_assign_call_result__pair()
    assert n == 7
    assert s == 'seven'


# ---- tuple_target_assign_arity_three_plus ----

def test_tuple_target_assign_arity_three_plus() -> None:
    # A fresh (never-declared) 3-way unpack, heterogeneous slot types.
    x, y, z = 1, 'two', 3.5
    assert x == 1
    assert y == 'two'
    assert z == 3.5

    # 4-way unpack, reassigning already-declared names.
    p: int = 0
    q: int = 0
    r: int = 0
    s: int = 0
    p, q, r, s = 10, 20, 30, 40
    assert p == 10
    assert q == 20
    assert r == 30
    assert s == 40

    # 3-way cyclic rotation (not just a pairwise swap): every slot on the
    # RHS must be read with the *pre*-rotation values, so this only comes
    # out right if the whole RHS tuple is materialized before any target
    # write lands.
    p, q, r = r, p, q
    assert p == 30
    assert q == 10
    assert r == 20


# ---- tuple_target_assign_complex_rhs ----

def test_tuple_target_assign_complex_rhs() -> None:
    base: int = 10
    scale: int = 3
    # Arbitrary (non-atomic) expressions as RHS elements, not just bare names.
    a: int = 0
    b: int = 0
    a, b = base + 1, base * scale
    assert a == 11
    assert b == 30

    # RHS elements that are themselves subscript/attribute reads, mixed with
    # arithmetic -- and the arithmetic reads the same list the targets write
    # into, so this also checks the RHS is fully evaluated up front.
    values: list[int] = [1, 2, 3]
    values[0], values[2] = values[2] + values[1], values[0] - 1
    assert values[0] == 5
    assert values[1] == 2
    assert values[2] == 0

    # Unpacking a tuple *stored in a variable* (neither a literal display
    # nor a direct call result) -- the general tuple-typed-RHS path, not the
    # literal-display fast path.
    stored: tuple[int, str] = (9, 'nine')
    m, w = stored
    assert m == 9
    assert w == 'nine'


# ---- tuple_target_assign_rhs_evaluated_once ----

tuple_target_assign_rhs_evaluated_once__calls: list[int] = [0]


def tuple_target_assign_rhs_evaluated_once__make_pair() -> tuple[int, int]:
    tuple_target_assign_rhs_evaluated_once__calls[0] = tuple_target_assign_rhs_evaluated_once__calls[0] + 1
    return 1, 2


def test_tuple_target_assign_rhs_evaluated_once() -> None:
    tuple_target_assign_rhs_evaluated_once__calls[0] = 0
    a: int = 0
    b: int = 0
    a, b = tuple_target_assign_rhs_evaluated_once__make_pair()
    assert a == 1
    assert b == 2
    # A side-effecting RHS call must be evaluated exactly once, not once per
    # target element.
    assert tuple_target_assign_rhs_evaluated_once__calls[0] == 1


# ---- tuple_target_assign_subscript_and_attribute_mix ----

class tuple_target_assign_subscript_and_attribute_mix__Holder:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x


def test_tuple_target_assign_subscript_and_attribute_mix() -> None:
    holder: tuple_target_assign_subscript_and_attribute_mix__Holder = (
        tuple_target_assign_subscript_and_attribute_mix__Holder(1)
    )
    arr: list[int] = [100, 200]
    # Swap a Subscript target with an Attribute target in the same statement.
    arr[0], holder.x = holder.x, arr[0]
    assert arr[0] == 1
    assert holder.x == 100


def tupletarget__call() -> tuple[tuple[int, int], int]:
    return ((1, 2), 3)


class tupletarget__Holder:
    path: tuple[int, ...]

    def __init__(self) -> None:
        self.path = ()


def test_tuple_target_assign_into_typed_targets() -> None:
    path: tuple[int, ...] = ()
    items: list[int] = []
    path, items = (1, 2), []
    items.append(3)
    assert path == (1, 2) and items == [3]
    thing: object = 0
    path, thing = tupletarget__call()
    assert path == (1, 2) and str(thing) == "3"
    h = tupletarget__Holder()
    slots: dict[str, object] = {}
    (h.path, slots["k"]), items = ((4,), "v"), [5]
    assert h.path == (4,) and slots["k"] == "v" and items == [5]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_tuple_target_assign_plain, test_tuple_target_assign_plain.__name__)
    registry.add_test_method(test_tuple_target_assign_subscript_swap, test_tuple_target_assign_subscript_swap.__name__)
    registry.add_test_method(test_tuple_target_assign_mixed_kinds, test_tuple_target_assign_mixed_kinds.__name__)
    registry.add_test_method(test_tuple_target_assign_call_result, test_tuple_target_assign_call_result.__name__)
    registry.add_test_method(test_tuple_target_assign_arity_three_plus, test_tuple_target_assign_arity_three_plus.__name__)
    registry.add_test_method(test_tuple_target_assign_complex_rhs, test_tuple_target_assign_complex_rhs.__name__)
    registry.add_test_method(test_tuple_target_assign_rhs_evaluated_once, test_tuple_target_assign_rhs_evaluated_once.__name__)
    registry.add_test_method(test_tuple_target_assign_subscript_and_attribute_mix, test_tuple_target_assign_subscript_and_attribute_mix.__name__)
    registry.add_test_method(test_tuple_target_assign_into_typed_targets,
                             test_tuple_target_assign_into_typed_targets.__name__)

# natpy-test: kind=case expect=run
# summary: a walrus (`:=`) target used directly as an `if`/`assert`/`while` test -- a bare
#   `if (x := v):` truthy test, or `(x := v) is not None`/`is None` -- previously either failed
#   to compile ("walrus assignment is only supported when nested inside a super().__init__()
#   argument") or, for a target reassigning an already-declared name, produced ill-typed C++
#   (the target stayed at its un-narrowed nullable storage type inside the guarded body,
#   because checker.cpp's compute_narrowing only ever recognized a bare `Name`/`isinstance()`
#   test, never a `NamedExpr`, so no narrowing shadow was ever computed for it). Found via a
#   game port: `if (quadrant := self._resolve_quadrant(...)) is not None:
#   used_nodes.add(quadrant)`-shaped code. Exercises every mutator that takes a narrowed
#   argument (set.add, list.append, dict[]=), a reference-category target (not just a
#   primitive), a target that reassigns an already-declared outer local, the guard-clause
#   ("is None: return", then reading the target afterward) form, and the `while` statement's own
#   analogue of the reassigns-a-predeclared-local shape (checker.cpp's check_if/check_assert
#   already typed the test before narrowing it; the While case didn't until this fix).
# exercises: 03-semantics/control-flow.md (walrus/NamedExpr); 01-type-system/nullability.md
#   §4 (control-flow narrowing)

from __future__ import annotations

from test_registry import ITestRegistry


class Point:
    x: int
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y


class Node:
    value: int
    child: Node | None

    def __init__(self, value: int, child: Node | None) -> None:
        self.value = value
        self.child = child


def find_int(flag: bool) -> int | None:
    if flag:
        return 42
    return None


def find_point(flag: bool) -> Point | None:
    if flag:
        return Point(1, 2)
    return None


_call_count: list[int] = [0]


def find_int_counting(flag: bool) -> int | None:
    _call_count[0] = _call_count[0] + 1
    if flag:
        return 42
    return None


def test_bare_truthy_walrus_set_add() -> None:
    s: set[int] = set()
    if x := find_int(True):
        s.add(x)
    assert len(s) == 1
    assert 42 in s


def test_bare_truthy_walrus_evaluates_source_once() -> None:
    # A nullable-numeric condition's truthiness needs the walrus-assigned value twice (a
    # presence check, then a not-equal-to-zero check) -- codegen must bind it once rather than
    # re-emitting (and so re-running, and for a walrus target re-*assigning*) the source
    # expression's own text a second time.
    _call_count[0] = 0
    if x := find_int_counting(True):
        assert x == 42
    assert _call_count[0] == 1


def find_zero(flag: bool) -> int | None:
    if flag:
        return 0
    return None


def test_bare_truthy_walrus_present_zero_is_falsy() -> None:
    # `x := find_zero(True)` is present-but-zero: Python's `if x:` is falsy there even though
    # the `std::optional<int64_t>` wrapping it is non-empty (`.has_value()` alone would
    # misreport this as truthy).
    entered = False
    if x := find_zero(True):
        entered = True
    assert not entered


def test_is_not_none_walrus_set_add_primitive() -> None:
    s: set[int] = set()
    if (x := find_int(True)) is not None:
        s.add(x)
    assert len(s) == 1
    assert 42 in s


def test_is_not_none_walrus_set_add_reference_type() -> None:
    s: set[Point] = set()
    if (p := find_point(True)) is not None:
        s.add(p)
    assert len(s) == 1


def test_is_not_none_walrus_reassigns_predeclared_local() -> None:
    s: set[int] = set()
    x: int | None = None
    if (x := find_int(True)) is not None:
        s.add(x)
    assert len(s) == 1
    assert 42 in s


def test_is_not_none_walrus_list_append() -> None:
    lst: list[int] = []
    if (x := find_int(True)) is not None:
        lst.append(x)
    assert len(lst) == 1
    assert lst[0] == 42


def test_is_not_none_walrus_dict_setitem() -> None:
    d: dict[str, int] = {}
    if (x := find_int(True)) is not None:
        d["k"] = x
    assert len(d) == 1
    assert d["k"] == 42


def test_is_none_guard_clause_walrus() -> None:
    # `x` must remain usable, at its narrowed non-null type, for the rest of
    # the enclosing block -- not just inside the (never taken here) if-body.
    if (x := find_int(True)) is None:
        assert False, "unreachable: find_int(True) always returns 42"
    else:
        assert x == 42


def sum_chain(head: Node) -> int:
    # while-loop analogue of test_is_not_none_walrus_reassigns_predeclared_local above: `node`
    # reassigns the already-declared `current` local on every iteration, and its `.value`
    # attribute is read directly inside the loop body with no redundant `if node is not None`
    # guard -- only compiles/narrows correctly if checker.cpp's While-statement handling passes
    # a typed test into compute_narrowing (see check_if's matching comment for why), exactly
    # like the `if`/`assert` call sites already did before this fix.
    total = 0
    current: Node | None = head
    while (node := current) is not None:
        total += node.value
        current = node.child
    return total


def test_while_walrus_reassigns_predeclared_local_attribute_access() -> None:
    chain = Node(1, Node(2, Node(3, None)))
    assert sum_chain(chain) == 6


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_bare_truthy_walrus_set_add, test_bare_truthy_walrus_set_add.__name__)
    registry.add_test_method(
        test_bare_truthy_walrus_evaluates_source_once, test_bare_truthy_walrus_evaluates_source_once.__name__
    )
    registry.add_test_method(
        test_bare_truthy_walrus_present_zero_is_falsy, test_bare_truthy_walrus_present_zero_is_falsy.__name__
    )
    registry.add_test_method(
        test_is_not_none_walrus_set_add_primitive, test_is_not_none_walrus_set_add_primitive.__name__
    )
    registry.add_test_method(
        test_is_not_none_walrus_set_add_reference_type, test_is_not_none_walrus_set_add_reference_type.__name__
    )
    registry.add_test_method(
        test_is_not_none_walrus_reassigns_predeclared_local,
        test_is_not_none_walrus_reassigns_predeclared_local.__name__,
    )
    registry.add_test_method(test_is_not_none_walrus_list_append, test_is_not_none_walrus_list_append.__name__)
    registry.add_test_method(test_is_not_none_walrus_dict_setitem, test_is_not_none_walrus_dict_setitem.__name__)
    registry.add_test_method(test_is_none_guard_clause_walrus, test_is_none_guard_clause_walrus.__name__)
    registry.add_test_method(
        test_while_walrus_reassigns_predeclared_local_attribute_access,
        test_while_walrus_reassigns_predeclared_local_attribute_access.__name__,
    )

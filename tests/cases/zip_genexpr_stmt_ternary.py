# natpy-test: kind=case expect=run
# summary: zip()/enumerate() tuple-generator destructuring (for-loop and comprehension), generator expressions passed to all()/any(), and a statement-position ternary (`expr if cond else None`)
# exercises: 03-semantics/control-flow.md, 02-runtime-library/tuple.md, 05-stdlib/builtins.md

from __future__ import annotations
from test_registry import ITestRegistry


# ---- for_loop_over_zip ----

def test_for_loop_over_zip() -> None:
    names: list[str] = ["a", "bb", "ccc"]
    lengths: list[int] = [1, 2, 3]
    total: int = 0
    joined: str = ""
    for name, length in zip(names, lengths):
        total = total + length
        joined = joined + name
    assert total == 6
    assert joined == "abbccc"

    # unequal-length iterables: zip stops at the shorter one.
    short: list[int] = [1, 2]
    long: list[int] = [10, 20, 30, 40]
    pair_count: int = 0
    pair_sum: int = 0
    for a, b in zip(short, long):
        pair_count = pair_count + 1
        pair_sum = pair_sum + a + b
    assert pair_count == 2
    assert pair_sum == 1 + 10 + 2 + 20


# ---- for_loop_over_enumerate ----

def test_for_loop_over_enumerate() -> None:
    letters: list[str] = ["x", "y", "z"]
    index_sum: int = 0
    joined: str = ""
    for i, c in enumerate(letters):
        index_sum = index_sum + i
        joined = joined + c
    assert index_sum == 0 + 1 + 2
    assert joined == "xyz"


# ---- comprehension_over_zip ----

def test_comprehension_over_zip() -> None:
    # `name` is left unresolved-generic by a bare (non-explicit) `zip()` call
    # (a separate, still-open gap -- NATPY_MIGRATION.md's grid_panel.py entry),
    # so this only exercises ops that work through the object-boxed fallback,
    # not a builtin like `len()` that requires a concrete static container type.
    names: list[str] = ["x", "y", "z"]
    weights: list[int] = [10, 20, 30]
    products: list[int] = [w * 2 for name, w in zip(names, weights)]
    assert products == [20, 40, 60]


# ---- genexpr_in_all_any ----

def test_genexpr_in_all_any() -> None:
    a: list[int] = [1, 2, 3]
    b: list[int] = [1, 2, 3]
    c: list[int] = [1, 2, 4]

    assert all(x == y for x, y in zip(a, b))
    assert not all(x == y for x, y in zip(a, c))
    assert any(x != y for x, y in zip(a, c))
    assert not any(x != y for x, y in zip(a, b))

    values: list[int] = [2, 4, 6, 8]
    assert all(v % 2 == 0 for v in values)
    assert not all(v > 4 for v in values)
    assert any(v > 4 for v in values)
    assert not any(v > 100 for v in values)

    empty: list[int] = []
    assert all(v > 0 for v in empty)
    assert not any(v > 0 for v in empty)


class _Item:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag


# Mirrors a real game's controls/panels/panel.py::_is_same_sequence exactly
# (list[object], `seq1 is seq2` fast path, `all(x == y for x, y in
# zip(seq1, seq2))` tail) -- reference-type elements only, matching that
# function's real callers (UI/data items, not boxed primitives): `object ==
# object` between two *boxed primitive* values (int/str/float) does not
# dispatch to the runtime type's own `__eq__` yet (falls back to identity),
# a separate, still-open gap unrelated to this fix -- see the PR discussion.
def _is_same_sequence(seq1: list[object], seq2: list[object]) -> bool:
    if seq1 is seq2:
        return True

    if len(seq1) != len(seq2):
        return False

    return all(x == y for x, y in zip(seq1, seq2))


def test_genexpr_helper_function_shape() -> None:
    a: _Item = _Item("a")
    b: _Item = _Item("b")
    x: list[object] = [a, b]
    y: list[object] = [a, b]
    z: list[object] = [a, _Item("b")]
    same_list: list[object] = x
    assert _is_same_sequence(x, same_list)
    assert _is_same_sequence(x, y)
    assert not _is_same_sequence(x, z)
    shorter: list[object] = [a]
    assert not _is_same_sequence(x, shorter)


# ---- statement_ternary ----

_log: list[str] = []


def _append_log(msg: str) -> None:
    _log.append(msg)


def test_statement_ternary_calls_branch() -> None:
    _log.clear()
    condition: bool = True
    _append_log("yes") if condition else None
    assert len(_log) == 1
    assert _log[0] == "yes"

    _log.clear()
    condition = False
    _append_log("yes") if condition else None
    assert len(_log) == 0


def test_statement_ternary_extend_children() -> None:
    children: list[int] = [1, 2, 3]
    collected: list[int] = []
    collected.extend(children) if children else None
    assert collected == [1, 2, 3]

    empty_children: list[int] = []
    collected2: list[int] = [9]
    collected2.extend(empty_children) if empty_children else None
    assert collected2 == [9]


def test_statement_ternary_else_branch_runs() -> None:
    _log.clear()
    flag: bool = False
    _append_log("a") if flag else _append_log("b")
    assert len(_log) == 1
    assert _log[0] == "b"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_for_loop_over_zip, test_for_loop_over_zip.__name__)
    registry.add_test_method(test_for_loop_over_enumerate, test_for_loop_over_enumerate.__name__)
    registry.add_test_method(test_comprehension_over_zip, test_comprehension_over_zip.__name__)
    registry.add_test_method(test_genexpr_in_all_any, test_genexpr_in_all_any.__name__)
    registry.add_test_method(test_genexpr_helper_function_shape, test_genexpr_helper_function_shape.__name__)
    registry.add_test_method(test_statement_ternary_calls_branch, test_statement_ternary_calls_branch.__name__)
    registry.add_test_method(test_statement_ternary_extend_children, test_statement_ternary_extend_children.__name__)
    registry.add_test_method(test_statement_ternary_else_branch_runs, test_statement_ternary_else_branch_runs.__name__)

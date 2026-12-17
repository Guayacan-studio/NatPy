# natpy-test: kind=case expect=run
# summary: a `[..]`/`{..}` literal written as a branch of a ternary / `or` chain builds itself as the use-site target type, through nested ternaries, container elements, call arguments and returns
# exercises: 01-type-system/generics.md, 02-runtime-library/collections.md, 03-semantics/functions-and-calls.md

from __future__ import annotations
from collections.abc import Callable
from test_registry import ITestRegistry


class tern__Base:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag


class tern__Left(tern__Base):
    def __init__(self) -> None:
        super().__init__("L")


class tern__Right(tern__Base):
    def __init__(self) -> None:
        super().__init__("R")


class tern__Deep(tern__Left):
    def __init__(self) -> None:
        super().__init__()
        self.tag = "D"


def _joined(xs: list[tern__Base]) -> str:
    out: str = ""
    for x in xs:
        out = out + x.tag

    return out


def _dict_total(d: dict[str, object]) -> int:
    total: int = 0
    for k in d:
        total = total + len(k)

    return total


def test_annotated_list_ternary() -> None:
    for flag in (True, False):
        xs: list[tern__Base] = [tern__Left()] if flag else []
        assert _joined(xs) == ("L" if flag else "")
        ys: list[tern__Base] = [] if flag else [tern__Right(), tern__Left()]
        assert _joined(ys) == ("" if flag else "RL")
        zs: list[tern__Base] = [tern__Left(), tern__Right()] if flag else [tern__Deep()]
        assert _joined(zs) == ("LR" if flag else "D")


def test_annotated_dict_and_set_ternary() -> None:
    for flag in (True, False):
        d: dict[str, object] = {"a": 1} if flag else {}
        assert len(d) == (1 if flag else 0)
        e: dict[str, object] = {} if flag else {"bb": "x", "c": 2.5}
        assert len(e) == (0 if flag else 2)
        f: dict[str, tern__Base] = {"l": tern__Left()} if flag else {"r": tern__Right(), "d": tern__Deep()}
        assert len(f) == (1 if flag else 2)
        s: set[object] = {1, 2} if flag else set()
        assert len(s) == (2 if flag else 0)
        t: set[int] = {1, 2, 3} if flag else set()
        assert len(t) == (3 if flag else 0)


def test_value_type_and_none_values() -> None:
    for flag in (True, False):
        ints: list[int] = [1, 2] if flag else []
        assert len(ints) == (2 if flag else 0)
        objs: list[object] = [1, "a"] if flag else []
        assert len(objs) == (2 if flag else 0)
        nul: dict[str, object | None] = {"k": None} if flag else {}
        assert len(nul) == (1 if flag else 0)
        floats: list[float] = [1.5] if flag else [2.5, 3.5]
        assert len(floats) == (1 if flag else 2)


def test_mixed_with_non_literal_branch() -> None:
    other: list[tern__Base] = [tern__Right()]
    odict: dict[str, object] = {"z": 0}
    for flag in (True, False):
        a: list[tern__Base] = [tern__Left()] if flag else other
        assert _joined(a) == ("L" if flag else "R")
        b: list[tern__Base] = other if flag else [tern__Left()]
        assert _joined(b) == ("R" if flag else "L")
        c: dict[str, object] = {"a": 1} if flag else odict
        assert len(c) == 1
        d: dict[str, object] = odict if flag else {"q": 1, "w": 2}
        assert len(d) == (1 if flag else 2)


def test_nested_ternaries() -> None:
    for a in (True, False):
        for b in (True, False):
            x: list[tern__Base] = [tern__Left()] if a else ([tern__Right()] if b else [])
            assert _joined(x) == ("L" if a else ("R" if b else ""))
            y: list[tern__Base] = [tern__Left()] if a else [tern__Right()] if b else []
            assert _joined(y) == ("L" if a else ("R" if b else ""))
            z: dict[str, object] = {"a": 1} if a else ({"k": 1, "j": 2} if b else {})
            assert len(z) == (1 if a else (2 if b else 0))
            w: list[tern__Base] = ([tern__Deep()] if a else []) if b else ([] if a else [tern__Right()])
            assert _joined(w) == (("D" if a else "") if b else ("" if a else "R"))


def test_deeply_nested_ternary() -> None:
    for n in (0, 1, 2, 3, 4):
        r: list[tern__Base] = (
            [tern__Left()]
            if n == 0
            else (
                [tern__Right()]
                if n == 1
                else ([tern__Deep()] if n == 2 else ([tern__Left(), tern__Right()] if n == 3 else []))
            )
        )
        assert _joined(r) == ("L", "R", "D", "LR", "")[n]


def test_ternary_arguments() -> None:
    for flag in (True, False):
        assert _joined([tern__Left()] if flag else []) == ("L" if flag else "")
        assert _joined([] if flag else [tern__Right()]) == ("" if flag else "R")
        assert _joined(xs=[tern__Left()] if flag else []) == ("L" if flag else "")
        assert _dict_total({"abc": 1} if flag else {}) == (3 if flag else 0)
        assert _dict_total(d={"abc": 1} if flag else {"z": "s"}) == (3 if flag else 1)


def _pick(flag: bool) -> list[tern__Base]:
    return [tern__Left()] if flag else []


def _pick_nested(a: bool, b: bool) -> list[tern__Base]:
    return [tern__Left()] if a else ([tern__Right()] if b else [])


def _pick_dict(flag: bool) -> dict[str, object]:
    return {"a": 1} if flag else {}


def test_ternary_returns() -> None:
    assert _joined(_pick(True)) == "L"
    assert _joined(_pick(False)) == ""
    assert _joined(_pick_nested(False, True)) == "R"
    assert _joined(_pick_nested(False, False)) == ""
    assert len(_pick_dict(True)) == 1
    assert len(_pick_dict(False)) == 0


class tern__Holder:
    items: list[tern__Base]
    meta: dict[str, object]

    def __init__(self, items: list[tern__Base], meta: dict[str, object]) -> None:
        self.items = items
        self.meta = meta


class tern__Panel(tern__Holder):
    def __init__(self, flag: bool) -> None:
        super().__init__([tern__Left()] if flag else [], {"a": 1} if flag else {})


class tern__KeywordPanel(tern__Holder):
    def __init__(self, flag: bool) -> None:
        super().__init__(items=[tern__Right()] if flag else [], meta={} if flag else {"a": 1})


class tern__Assigned:
    items: list[tern__Base]

    def __init__(self, flag: bool) -> None:
        self.items = [tern__Left()] if flag else []

    def reset(self, flag: bool) -> None:
        self.items = [tern__Deep()] if flag else [tern__Right()]


def test_constructor_and_attribute_targets() -> None:
    for flag in (True, False):
        h: tern__Holder = tern__Holder([tern__Left()] if flag else [], {"a": 1} if flag else {})
        assert _joined(h.items) == ("L" if flag else "")
        assert len(h.meta) == (1 if flag else 0)
        k: tern__Holder = tern__Holder(items=[] if flag else [tern__Right()], meta={} if flag else {"a": 1})
        assert _joined(k.items) == ("" if flag else "R")
        p: tern__Panel = tern__Panel(flag)
        assert _joined(p.items) == ("L" if flag else "")
        assert len(p.meta) == (1 if flag else 0)
        q: tern__KeywordPanel = tern__KeywordPanel(flag)
        assert _joined(q.items) == ("R" if flag else "")
        assert len(q.meta) == (0 if flag else 1)
        a: tern__Assigned = tern__Assigned(flag)
        assert _joined(a.items) == ("L" if flag else "")
        a.reset(flag)
        assert _joined(a.items) == ("D" if flag else "R")


def test_ternary_inside_literals_and_comprehensions() -> None:
    for flag in (True, False):
        rows: list[list[tern__Base]] = [[tern__Left()] if flag else [], [tern__Right()]]
        assert len(rows) == 2
        assert _joined(rows[0]) == ("L" if flag else "")
        by_name: dict[str, list[tern__Base]] = {"x": [tern__Left()] if flag else [], "y": []}
        assert len(by_name["x"]) == (1 if flag else 0)
        grid: list[list[tern__Base]] = [[tern__Deep()] if i % 2 == 0 else [] for i in range(4)]
        assert len(grid) == 4
        assert _joined(grid[0]) == "D"
        assert _joined(grid[1]) == ""
        objs: list[dict[str, object]] = [{"a": 1} if flag else {}, {}]
        assert len(objs[0]) == (1 if flag else 0)
        bag: dict[str, dict[str, object]] = {"k": {"a": 1} if flag else {}}
        assert len(bag["k"]) == (1 if flag else 0)
        deep: list[list[list[tern__Base]]] = [[[tern__Left()] if flag else []]]
        assert len(deep[0][0]) == (1 if flag else 0)


def _or_chain(xs: list[tern__Base] | None) -> list[tern__Base]:
    return xs or [tern__Left()]


def _or_ternary_chain(xs: list[tern__Base] | None, flag: bool) -> list[tern__Base]:
    y: list[tern__Base] = xs or ([tern__Right()] if flag else [])
    return y


def _three_way_or(a: list[tern__Base] | None, b: list[tern__Base] | None) -> list[tern__Base]:
    return a or b or [tern__Right()]


def test_or_and_chains() -> None:
    assert _joined(_or_chain(None)) == "L"
    assert _joined(_or_chain([tern__Right()])) == "R"
    assert _joined(_or_ternary_chain(None, True)) == "R"
    assert _joined(_or_ternary_chain(None, False)) == ""
    assert _joined(_or_ternary_chain([tern__Left()], False)) == "L"
    assert _joined(_three_way_or(None, None)) == "R"
    assert _joined(_three_way_or(None, [tern__Left()])) == "L"
    assert _joined(_three_way_or([tern__Deep()], [tern__Left()])) == "D"
    other: list[tern__Base] | None = None
    both: list[tern__Base] = other or [tern__Deep()] if len(_pick(True)) == 1 else []
    assert _joined(both) == "D"


def test_walrus_ternary() -> None:
    for flag in (True, False):
        # No use-site target: the walrus variable takes the ternary's own joined type.
        n: int = len(tmp := [tern__Left()] if flag else [])
        assert n == (1 if flag else 0)
        assert len(tmp) == n
        tmp.append(tern__Left())
        assert len(tmp) == n + 1
        if (probe := [tern__Right(), tern__Right()] if flag else []):
            assert len(probe) == 2
        else:
            assert not flag


def test_parenthesized_ternary() -> None:
    for flag in (True, False):
        xs: list[tern__Base] = ([tern__Left()] if flag else [])
        assert _joined(xs) == ("L" if flag else "")
        ys: list[tern__Base] = (([tern__Left()]) if (flag) else ([]))
        assert _joined(ys) == ("L" if flag else "")


_TERN_FLAG: bool = True
_TERN_ITEMS: list[tern__Base] = [tern__Left()] if _TERN_FLAG else []
_TERN_META: dict[str, object] = {"a": 1} if _TERN_FLAG else {}


def _apply(f: Callable[[], list[tern__Base]]) -> int:
    return len(f())


def test_module_level_and_lambda_targets() -> None:
    assert _joined(_TERN_ITEMS) == "L"
    assert len(_TERN_META) == 1
    assert _apply(lambda: [tern__Left()] if _TERN_FLAG else []) == 1
    assert _apply(lambda: [] if _TERN_FLAG else [tern__Right()]) == 0


def test_ternary_with_comprehension_and_call_branches() -> None:
    for flag in (True, False):
        a: list[tern__Base] = [tern__Left() for _ in range(2)] if flag else []
        assert _joined(a) == ("LL" if flag else "")
        b: set[tern__Base] = {tern__Left()} if flag else set()
        assert len(b) == (1 if flag else 0)
        c: dict[str, tern__Base] = {"a": tern__Left()} if flag else dict()
        assert len(c) == (1 if flag else 0)
        d: dict[str, tern__Base] = {k: tern__Right() for k in ("x", "y")} if flag else {}
        assert len(d) == (2 if flag else 0)
        e: list[tern__Base] = list() if flag else [tern__Right()]
        assert _joined(e) == ("" if flag else "R")
        f: list[tern__Base] = [tern__Left()] if flag else list(a)
        assert len(f) == (1 if flag else 0)


def test_ternary_result_is_a_fresh_mutable_container() -> None:
    for flag in (True, False):
        xs: list[tern__Base] = [tern__Left()] if flag else []
        xs.append(tern__Right())
        assert _joined(xs) == ("LR" if flag else "R")
        d: dict[str, object] = {"a": 1} if flag else {}
        d["b"] = "two"
        assert len(d) == (2 if flag else 1)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_annotated_list_ternary, test_annotated_list_ternary.__name__)
    registry.add_test_method(test_annotated_dict_and_set_ternary, test_annotated_dict_and_set_ternary.__name__)
    registry.add_test_method(test_value_type_and_none_values, test_value_type_and_none_values.__name__)
    registry.add_test_method(test_mixed_with_non_literal_branch, test_mixed_with_non_literal_branch.__name__)
    registry.add_test_method(test_nested_ternaries, test_nested_ternaries.__name__)
    registry.add_test_method(test_deeply_nested_ternary, test_deeply_nested_ternary.__name__)
    registry.add_test_method(test_ternary_arguments, test_ternary_arguments.__name__)
    registry.add_test_method(test_ternary_returns, test_ternary_returns.__name__)
    registry.add_test_method(test_constructor_and_attribute_targets, test_constructor_and_attribute_targets.__name__)
    registry.add_test_method(
        test_ternary_inside_literals_and_comprehensions, test_ternary_inside_literals_and_comprehensions.__name__
    )
    registry.add_test_method(test_or_and_chains, test_or_and_chains.__name__)
    registry.add_test_method(test_module_level_and_lambda_targets, test_module_level_and_lambda_targets.__name__)
    registry.add_test_method(
        test_ternary_with_comprehension_and_call_branches, test_ternary_with_comprehension_and_call_branches.__name__
    )
    registry.add_test_method(test_walrus_ternary, test_walrus_ternary.__name__)
    registry.add_test_method(test_parenthesized_ternary, test_parenthesized_ternary.__name__)
    registry.add_test_method(
        test_ternary_result_is_a_fresh_mutable_container, test_ternary_result_is_a_fresh_mutable_container.__name__
    )
